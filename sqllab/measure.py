"""Turns the client's notes and the recovered database into numbers. No SQL in here."""

from decimal import Decimal

from .client import Confirmed


def downtime(confirmed: list[Confirmed], failed_at: float) -> float:
    """The longest the client went without a confirmed order, from just before the failure onwards."""
    times = [c.at for c in confirmed]
    before = [t for t in times if t <= failed_at]
    window = before[-1:] + [t for t in times if t > failed_at]
    return max((b - a for a, b in zip(window, window[1:], strict=False)), default=0.0)


def lost_orders(confirmed: list[Confirmed], saved: dict[int, Decimal]) -> list[Confirmed]:
    """Orders the shop confirmed to the client that are missing from the recovered database."""
    return [c for c in confirmed if c.ref not in saved]


def loss_window(lost: list[Confirmed], failed_at: float) -> float:
    """How far back the loss reaches: the age of the oldest lost order when the failure hit."""
    return max(0.0, failed_at - min(c.at for c in lost)) if lost else 0.0


def altered_orders(confirmed: list[Confirmed], saved: dict[int, Decimal]) -> list[Confirmed]:
    """Orders that are there, but not with the total the client was told."""
    return [c for c in confirmed if c.ref in saved and saved[c.ref] != c.total]


def timeline(
    confirmed: list[Confirmed], lost: list[Confirmed], failed_at: float, bucket: float = 0.5
) -> list[list[float]]:
    """Orders per bucket, as [seconds from the failure, confirmed, lost later], including empty buckets."""
    if not confirmed:
        return []
    gone = {c.ref for c in lost}
    slots = [(int((c.at - failed_at) // bucket), c.ref in gone) for c in confirmed]
    first, last = min(slots)[0], max(slots)[0]
    counts = {slot: [0, 0] for slot in range(first, last + 1)}
    for slot, is_lost in slots:
        counts[slot][0] += 1
        counts[slot][1] += is_lost
    return [[round(slot * bucket, 2), *count] for slot, count in counts.items()]
