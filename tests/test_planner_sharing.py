"""Batteries that share a house import limit are all charged at the cheap rate where there is room for it (#724)."""
from datetime import datetime, timedelta, timezone

from core.planner import Need, plan_charge
from core.rates import Slot

NOW = datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc)
HALF = timedelta(minutes=30)
SLOTS = [Slot(NOW + i * HALF, NOW + (i + 1) * HALF, 0.07 if 8 <= i < 16 else 0.30) for i in range(24)]      # four cheap hours


def power_at(allocs, slot, did=None):
    return sum(a.power_w for a in allocs if a.start <= slot.start < a.end and did in (None, a.device_id))


def test_a_slow_battery_is_not_pushed_out_of_the_cheap_hours_by_an_efficient_one():
    # the slow one needs all four cheap hours at its own 1000 W; the quick one, more efficient, would fill the limit first
    needs = [Need("quick", 20, 10000, 3000, 100, efficiency=0.95), Need("slow", 20, 4600, 1000, 100, efficiency=0.92)]
    for spread in (False, True):
        allocs, unmet = plan_charge(NOW, SLOTS[-1].end, needs, SLOTS, 3200, spread=spread)
        assert not unmet and {a.price for a in allocs} == {0.07}, allocs
        assert all(power_at(allocs, s) <= 3200 and power_at(allocs, s, "slow") <= 1000 for s in SLOTS)


def test_the_efficient_battery_still_goes_first_where_it_costs_no_more():
    needs = [Need("a", 50, 5000, 2500, 100, efficiency=0.95), Need("b", 50, 5000, 2500, 100, efficiency=0.85)]
    allocs, unmet = plan_charge(NOW, SLOTS[-1].end, needs, SLOTS, 2500)
    assert not unmet and min((a for a in allocs), key=lambda a: a.start).device_id == "a"


def test_another_order_than_price_is_kept_to():
    """Half-hours chosen by carbon: the plans are compared by that, not by price."""
    green = lambda s: (0.0 if s.start < NOW + 4 * HALF else 1.0, s.start)
    needs = [Need("quick", 20, 4000, 3000, 100, efficiency=0.95), Need("slow", 60, 4600, 1000, 100, efficiency=0.92)]
    allocs, unmet = plan_charge(NOW, SLOTS[-1].end, needs, SLOTS, 3000, key=green)
    assert not unmet and all(power_at(allocs, s) <= 3000 for s in SLOTS) and all(a.start < NOW + 6 * HALF for a in allocs)
