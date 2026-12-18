"""The shop's client: places orders at a steady rate and writes down every one that was confirmed."""

import threading
import time
from dataclasses import dataclass
from decimal import Decimal

from .server import Error, connect


@dataclass(frozen=True)
class Confirmed:
    ref: int
    total: Decimal
    at: float  # time.monotonic() when the server's confirmation arrived


class Client:
    """Knows nothing about failures. It keeps trying, like a checkout page would."""

    def __init__(self, server: str, per_second: float):
        self.server = server  # change this to send the client to the other server
        self.confirmed: list[Confirmed] = []
        self.errors: list[str] = []
        self._pause = 1 / per_second
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=30)

    def _loop(self) -> None:
        ref = 0
        conn = connected_to = None
        while not self._stop.is_set():
            # Every attempt gets a new number. If the server fails after saving an order but before
            # confirming it, trying again with the same number could not tell the two apart.
            ref += 1
            try:
                if conn is None or connected_to != self.server:
                    connected_to = self.server
                    conn = connect(connected_to, "Shop", "shop_app", login_timeout=2, timeout=5)
                cursor = conn.cursor()
                cursor.execute("EXEC dbo.PlaceOrder ?", (ref,))
                total = cursor.fetchone()[0]
                cursor.close()
                self.confirmed.append(Confirmed(ref, total, time.monotonic()))
                self._stop.wait(self._pause)
            except Error as error:
                self.errors.append(str(error).rpartition("[SQL Server]")[2])
                try:
                    if conn is not None:
                        conn.close()
                except Error:
                    pass
                conn = None
                self._stop.wait(0.1)

    def wait_for_order_after(self, moment: float, timeout: float = 60) -> None:
        deadline = time.monotonic() + timeout
        while not (self.confirmed and self.confirmed[-1].at > moment):
            if time.monotonic() > deadline:
                last = self.errors[-1] if self.errors else "no error seen"
                raise TimeoutError(f"the client could not place an order again: {last}")
            time.sleep(0.02)

    def wait_for_error_after(self, count: int, timeout: float = 30) -> str:
        deadline = time.monotonic() + timeout
        while len(self.errors) <= count:
            if time.monotonic() > deadline:
                raise TimeoutError("the client never noticed the failure")
            time.sleep(0.01)
        return self.errors[count]
