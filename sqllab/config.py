"""Settings shared by every drill."""

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# How often the transaction log is backed up. A real shop might do this every 5-15 minutes; the lab
# uses seconds so that a drill takes under a minute. It decides how much a lost server can cost.
LOG_BACKUP_INTERVAL_S = 6.0

ORDERS_PER_SECOND = 40


@dataclass(frozen=True)
class Objective:
    """What a drill must achieve to pass."""

    max_downtime_s: float  # longest time the client may be unable to place an order (RTO)
    max_loss_window_s: float  # age of the oldest lost order at the moment of failure (RPO)


OBJECTIVES = {
    "crash": Objective(max_downtime_s=60, max_loss_window_s=0),
    "dropped-table": Objective(max_downtime_s=60, max_loss_window_s=0),
    "corrupt-page": Objective(max_downtime_s=5, max_loss_window_s=0),
    # Orders placed since the last log backup are gone. One interval, plus the time a backup takes.
    "lost-server": Objective(max_downtime_s=60, max_loss_window_s=LOG_BACKUP_INTERVAL_S + 2),
}
