"""An X1 handed back to a mode the Anker app runs (16 Dynamic Tariff, 20 app-managed): writing that mode back does not start the
app's schedule again (afewyards/anker-x1-ha, firmware 1.0.19.16), so an alert asks the user to choose it in the app. It clears
when HomePower takes the X1 again, or after HANDBACK_NOTE_S. A hand-back to any other mode raises nothing. (Real HA, simulated X1.)"""
import os, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import asyncio, tempfile
from types import SimpleNamespace
import conftest  # noqa
import _harness  # noqa: F401 - Python 3.12+ server shutdown (see _harness.py)
from test_drivers import FakeAnker
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.util import dt as dt_util
from custom_components.homepower.manager import HomePowerManager
from custom_components.homepower.coordinator import HomePowerCoordinator
from custom_components.homepower.core.models import Desired, Mode
from custom_components.homepower.drivers import anker


def mk_entry():
    return ConfigEntry(data={}, disabled_by=None, discovery_keys={}, domain="homepower", entry_id="e1", minor_version=1, options={},
                       pref_disable_new_entities=False, pref_disable_polling=False, source="user", subentries_data=[],
                       title="HomePower", unique_id="homepower", version=1)


async def cycle(coord, n=2):
    for _ in range(n):
        coord._snap.devices["x"].last_apply = None
        await coord._async_update_data()


async def main():
    dt_util.set_default_time_zone(dt_util.get_time_zone("Europe/London"))
    dev = FakeAnker(); srv = await asyncio.start_server(dev.handle, "127.0.0.1", 0); port = srv.sockets[0].getsockname()[1]
    dev.hold[10064] = 16                                             # the user runs it on the app's Dynamic Tariff
    tmp = tempfile.mkdtemp()
    hass = HomeAssistant(tmp); hass.config.config_dir = tmp
    entry = mk_entry()
    mgr = HomePowerManager(hass); await mgr.async_load()
    coord = HomePowerCoordinator(hass, entry, mgr, *mgr.build()); mgr.coordinator = coord
    _harness.attach(hass, entry, mgr)
    hass.config_entries = SimpleNamespace(async_get_known_entry=lambda i: entry)
    await mgr.save_device({"device_id": "x", "name": "X1", "kind": "anker_x1", "connection": {"host": "127.0.0.1", "port": port},
                           "control_enabled": True})
    key = "handback:x"

    coord.set_override(["x"], Desired(Mode.CHARGE, 1500), 30)
    await cycle(coord)
    assert dev.hold[10064] == 3, dev.hold[10064]
    assert key not in coord.alerts.active(), "nothing handed back yet"
    coord.clear_override()
    await cycle(coord, 3)
    assert dev.hold[10064] == 16, ("handed back to its Dynamic Tariff", dev.hold[10064])
    assert key in coord.alerts.active(), sorted(coord.alerts.active())
    assert "Dynamic Tariff" in coord._alert_msgs.get(key, "") and "Anker app" in coord._alert_msgs.get(key, ""), coord._alert_msgs.get(key)
    print("1 handed back to Dynamic Tariff: the alert asks to choose it in the Anker app")

    coord.set_override(["x"], Desired(Mode.CHARGE, 1500), 30)       # taken again: the reminder ends
    await cycle(coord)
    assert dev.hold[10064] == 3 and key not in coord.alerts.active(), sorted(coord.alerts.active())
    print("2 taken again: the alert clears")

    coord.clear_override()
    await cycle(coord, 3)
    assert key in coord.alerts.active()
    drv = mgr._adapters["x"][1].driver
    drv.app_mode_handback = (16, drv.app_mode_handback[1] - anker.HANDBACK_NOTE_S - 1)    # long ago
    await cycle(coord, 1)
    assert key not in coord.alerts.active(), sorted(coord.alerts.active())
    print("3 after a while the alert clears by itself")

    dev.hold[10064] = 0                                              # self-consumption: its own logic, nothing to choose again
    coord.set_override(["x"], Desired(Mode.CHARGE, 1500), 30)
    await cycle(coord)
    coord.clear_override()
    await cycle(coord, 3)
    assert dev.hold[10064] == 0 and key not in coord.alerts.active(), (dev.hold[10064], sorted(coord.alerts.active()))
    print("4 handed back to self-consumption: no alert")
    print("E2E_X1_HANDBACK_NOTE OK")
    await coord.async_close()
    await mgr.async_close()
    srv.close()
    await hass.async_stop(force=True)

asyncio.run(main())
