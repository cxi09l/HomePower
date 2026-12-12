"""The catalogue entries and setup validation for the batteries of #450-#468: connection fields checked by their type, the
profile's own defaults, and the entity-form batteries with a strategy of their own."""
import pytest

from core.models import Mode
from core.profiles import DRIVERS, PROFILE_BY_ID, PROFILES
from core.serde import ValidationError, _fields, device_from_dict

BASE = {"capacity_wh": 5000, "max_charge_w": 2000, "max_discharge_w": 2000}


def dev(kind, conn=None, **kw):
    return device_from_dict({"device_id": "b", "name": "B", "kind": kind, **BASE, "connection": conn or {}, **kw})


def test_every_new_driver_is_in_the_catalogue():
    for kind in ("alphaess", "huawei_luna2000", "marstek_venus", "solis_hybrid", "zonneplan_nexus", "sungrow_sh", "solax_hybrid",
                 "foxess_h1", "foxess_h3", "victron_gx_ess", "sunsynk_hybrid", "solaredge_storedge", "sigenergy", "zendure_solarflow", "sessy",
                 "indevolt", "homewizard_plugin_battery", "hoymiles_ms_a2", "hoymiles_hibattery", "tesla_powerwall",
                 "anker_solarbank_cloud", "goodwe"):
        p = PROFILE_BY_ID[kind]
        spec = DRIVERS[p["driver"]]
        assert spec.get("form") in ("fields", "entities") and spec["setup_help"], kind
    assert len({p["id"] for p in PROFILES}) == len(PROFILES)


def test_fields_are_checked_by_type():
    c = dev("marstek_venus", {"host": " 10.0.0.3 ", "model": "e_v3", "serial": "S1"}).extra["connection"]
    assert c == {"host": "10.0.0.3", "port": 502, "unit_id": 1, "model": "e_v3", "serial": "S1"}
    assert dev("foxess_h3", {"host": "fox.local"}).extra["connection"]["model"] == "h3"           # the profile's own default
    assert dev("alphaess", {"host": "10.0.0.1"}).extra["connection"]["unit_id"] == 85
    assert dev("solaredge_storedge", {"host": "fe80::1"}).extra["connection"]["port"] == 1502
    assert dev("victron_gx_ess", {"host": "h", "vebus_unit": "228", "phases": "3"}).extra["connection"]["vebus_unit"] == 228
    s = dev("sessy", {"host": "h", "username": "abc", "password": " p w "}).extra["connection"]
    assert s["password"] == " p w "                                       # a password is kept exactly as typed
    assert "battery_host" not in dev("homewizard_plugin_battery", {"host": "h"}).extra["connection"]
    with pytest.raises(ValidationError, match="IP address is required"):
        dev("alphaess", {})
    with pytest.raises(ValidationError, match="host name"):
        dev("alphaess", {"host": "10.0.0.1/evil"})
    with pytest.raises(ValidationError, match="too long"):
        dev("alphaess", {"host": "a" * 254})
    with pytest.raises(ValidationError, match="Model must be one of"):
        dev("marstek_venus", {"host": "h", "model": "z"})
    with pytest.raises(ValidationError, match="Port"):
        dev("alphaess", {"host": "h", "port": 70000})
    with pytest.raises(ValidationError, match="only letters"):
        dev("hoymiles_ms_a2", {"device_id": "a/#"})
    with pytest.raises(ValidationError, match="Password"):
        dev("sessy", {"host": "h", "username": "abc"})
    flags = _fields([{"k": "flag", "label": "Flag", "type": "bool", "default": True}], {}, {})
    assert flags == {"flag": True}


def test_modes_and_power_control_per_battery():
    assert dev("solis_hybrid", {"host": "h"}).caps.supported_modes == frozenset({Mode.AUTO, Mode.CHARGE, Mode.DISCHARGE})
    hw = dev("homewizard_plugin_battery", {"host": "h"})
    assert hw.caps.supported_modes == frozenset({Mode.AUTO, Mode.CHARGE, Mode.HOLD}) and hw.caps.power_control is False
    assert dev("sunsynk_hybrid", {"host": "h"}).caps.supported_modes == frozenset(Mode)


def test_entity_form_batteries():
    pw = dev("tesla_powerwall", entities={"soc": "sensor.c", "power": "sensor.p", "reserve": "number.r", "junk": "x"})
    assert pw.extra["driver"] == "tesla_powerwall" and pw.extra["entities"] == {"soc": "sensor.c", "power": "sensor.p", "reserve": "number.r"}
    assert pw.extra["strategy"] == "generic" and pw.extra["mode_map"] == {} and "connection" not in pw.extra
    with pytest.raises(ValidationError, match="Backup reserve"):
        dev("tesla_powerwall", entities={"soc": "sensor.c", "power": "sensor.p"})
    ak = dev("anker_solarbank_cloud", entities={"soc": "sensor.s", "power": "sensor.p", "mode": "select.u", "set_power": "number.o"},
             mode_map={"auto": "smartmeter", "discharge": "manual", "hold": "manual"})
    assert ak.extra["strategy"] == "anker_solix" and ak.caps.supported_modes == frozenset({Mode.AUTO, Mode.DISCHARGE, Mode.HOLD})
    with pytest.raises(ValidationError, match="Hold"):
        dev("anker_solarbank_cloud", entities={"soc": "sensor.s", "power": "sensor.p", "mode": "select.u", "set_power": "number.o"},
            mode_map={"auto": "smartmeter", "discharge": "manual"})
