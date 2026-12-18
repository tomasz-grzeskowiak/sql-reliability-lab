from decimal import Decimal

from sqllab.client import Confirmed
from sqllab.measure import altered_orders, downtime, loss_window, lost_orders, timeline


def orders(*times):
    return [Confirmed(ref, Decimal("10.00"), at) for ref, at in enumerate(times, start=1)]


def test_downtime_is_the_gap_around_the_failure():
    assert downtime(orders(1.0, 1.25, 4.25, 4.5), failed_at=1.5) == 3.0


def test_downtime_ignores_slow_moments_before_the_failure():
    assert downtime(orders(1.0, 9.0, 9.5, 10.0), failed_at=9.6) == 0.5


def test_downtime_sees_a_later_gap_too():
    # e.g. a page restore that blocks the shop long after the damage was done
    assert downtime(orders(1.0, 1.5, 2.0, 7.0), failed_at=1.2) == 5.0


def test_lost_orders_and_how_far_back_they_reach():
    confirmed = orders(1.0, 2.0, 3.0, 9.0)
    lost = lost_orders(confirmed, {1: Decimal("10.00"), 4: Decimal("10.00")})
    assert [c.ref for c in lost] == [2, 3]
    assert loss_window(lost, failed_at=3.5) == 1.5
    assert loss_window([], failed_at=3.5) == 0


def test_altered_order_is_not_the_same_as_a_lost_one():
    confirmed = orders(1.0, 2.0)
    assert [c.ref for c in altered_orders(confirmed, {1: Decimal("9.99")})] == [1]


def test_timeline_keeps_the_empty_buckets():
    confirmed = orders(9.6, 9.7, 11.2)
    assert timeline(confirmed, confirmed[1:2], failed_at=10.0) == [
        [-0.5, 2, 1],
        [0.0, 0, 0],
        [0.5, 0, 0],
        [1.0, 1, 0],
    ]
