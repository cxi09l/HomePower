from core.models import Desired, Mode
from core.serde import ValidationError, device_from_dict
from core.strategies import interpret, plan
import pytest

BASE = {"name": "B", "capacity_wh": 5000, "max_charge_w": 3000, "max_discharge_w": 2500, "min_soc": 10}


def generic():
    return device_from_dict({**BASE, "device_id": "g", "kind": "custom",
        "entities": {"soc": "sensor.a", "power": "sensor.b", "mode": "select.c", "set_power": "number.d"},
        "mode_map": {"auto": "A", "charge": "C", "discharge": "D", "hold": "H"}})


def test_generic_plan_orders_limits_before_mode():
    c = generic()
    p = plan(c.extra, c.caps, Desired(Mode.CHARGE, 1000))
    assert [x[0] for x in p] == ["number", "select"] and p[-1][2]["option"] == "C"


def test_generic_read_back_and_sign():
    c = generic()
    a = interpret(c.extra, c.caps, {"soc": "50", "power": "800", "mode": "D", "set_power": "800"})
    assert (a.mode, a.set_power_w, a.power_w, a.online) == (Mode.DISCHARGE, 800, 800.0, True)
    assert interpret(c.extra, c.caps, {"mode": "unavailable"}).online is False


def test_generic_requires_entities_and_modes():
    with pytest.raises(ValidationError):
        device_from_dict({**BASE, "device_id": "g", "kind": "custom", "entities": {"soc": "sensor.a"}, "mode_map": {}})
    with pytest.raises(ValidationError):
        device_from_dict({**BASE, "device_id": "g", "kind": "custom",
                          "entities": {"soc": "sensor.a", "power": "sensor.b", "mode": "select.c", "set_power": "number.d"},
                          "mode_map": {"auto": "A"}})


def test_generic_plan_clamps_power_to_the_battery_limit():
    c = generic()                                           # max charge 3000 / discharge 2500
    assert plan(c.extra, c.caps, Desired(Mode.CHARGE, 99999))[0][2]["value"] == 3000
    assert plan(c.extra, c.caps, Desired(Mode.DISCHARGE, 99999))[0][2]["value"] == 2500


def test_an_option_shared_by_two_modes_reads_back_as_unknown_not_as_the_wrong_one():
    from core.reconcile import diff
    c = device_from_dict({**BASE, "device_id": "g", "kind": "custom",
        "entities": {"soc": "sensor.a", "power": "sensor.b", "mode": "select.c", "set_power": "number.d"},
        "mode_map": {"auto": "Self", "charge": "C", "discharge": "D", "hold": "Self"}})
    a = interpret(c.extra, c.caps, {"soc": "50", "power": "0", "mode": "Self"})
    assert a.mode is None                                       # could be Auto or Hold
    assert not diff(Desired(Mode.AUTO), a)                      # handing back is not re-sent every cycle
    assert interpret(c.extra, c.caps, {"soc": "50", "power": "0", "mode": "C"}).mode is Mode.CHARGE


SOLIS = {"soc": "sensor.a", "power": "sensor.b", "mode": "select.c", "set_power": "number.chg", "set_power_discharge": "number.dis"}


def test_a_shared_option_is_not_taken_for_every_mode():
    """#562: a Charge that ended by itself read as unknown, which counted as 'as wanted', and was never sent again."""
    from core.reconcile import Decision, decide, diff
    c = device_from_dict({**BASE, "device_id": "g", "kind": "custom", "entities": SOLIS,
                          "mode_map": {"auto": "None", "charge": "C", "discharge": "D", "hold": "None"}})
    a = interpret(c.extra, c.caps, {"soc": "50", "power": "0", "mode": "None", "set_power": "1000"})
    assert a.mode is None and a.maybe == (Mode.AUTO, Mode.HOLD)
    assert a.could_be(Mode.AUTO) and a.could_be(Mode.HOLD) and not a.could_be(Mode.CHARGE)
    assert decide(Desired(Mode.CHARGE, 1000), a, now=0, last_apply=None)[0] is Decision.APPLY
    assert diff(Desired(Mode.CHARGE, 1000), a)[0].actual == "auto / hold"
    a = interpret(c.extra, c.caps, {"soc": "50", "power": "0", "mode": "Something else"})
    assert a.mode is None and not a.maybe and a.could_be(Mode.CHARGE)       # an option not in the map: not known at all


def test_a_discharge_set_point_of_its_own():
    c = device_from_dict({**BASE, "device_id": "g", "kind": "custom", "entities": SOLIS,
                          "mode_map": {"auto": "None", "charge": "C", "discharge": "D"}})
    assert plan(c.extra, c.caps, Desired(Mode.DISCHARGE, 900))[0][2] == {"entity_id": "number.dis", "value": 900}
    assert plan(c.extra, c.caps, Desired(Mode.CHARGE, 800))[0][2] == {"entity_id": "number.chg", "value": 800}
    st = {"soc": "50", "power": "0", "set_power": "800", "set_power_discharge": "900"}
    assert interpret(c.extra, c.caps, {**st, "mode": "D"}).set_power_w == 900
    assert interpret(c.extra, c.caps, {**st, "mode": "C"}).set_power_w == 800


def test_a_battery_with_no_hold():
    c = device_from_dict({**BASE, "device_id": "g", "kind": "custom", "entities": SOLIS,
                          "mode_map": {"auto": "None", "charge": "C", "discharge": "D", "hold": ""}})
    assert c.caps.supported_modes == {Mode.AUTO, Mode.CHARGE, Mode.DISCHARGE}
    with pytest.raises(ValueError):
        plan(c.extra, c.caps, Desired(Mode.HOLD))
