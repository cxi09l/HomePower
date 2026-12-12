"""SolaX hybrid inverters (X1 / X3 Hybrid Gen4 and later) over Modbus TCP: the inverter's LAN port or a Modbus-capable
Pocket WiFi / LAN dongle (#461).

Port 502, unit id 1. 32-bit values are sent low word first.

  Input: 0x1C battery SOC (%), 0x16 battery power (i16, W, + charging), 0x18 battery temperature (i16, degC), 0x0A / 0x0B
  PV1 / PV2 power (W), 0x46-47 feed-in power (i32, W, + exporting)
  Remote control ("VPP" mode 1, power control; Gen4 and later): one FC16 write at 0x7C of mode (1), target set type (1 =
  set), active power (i32, W: + charging, - discharging, on the inverter's AC side), reactive power (i32, 0), duration (s),
  target SOC, target energy (u32), charge/discharge power (i32), timeout (s). Mode 0 (all zeros) ends it.

The command lasts DURATION_S and then the inverter goes back to its own work mode by itself: HomePower sends it again every
minute while it holds the battery. Hold is power control at 0 W on the AC side (its own solar still charges the battery).
Gen2 / Gen3 inverters have no remote control: monitor them, or use Add battery > Anything else with the integration's work
mode.

The registers are from SolaX's Modbus document and the homeassistant-solax-modbus integration (wills106) that implements it
(read for the protocol only, no code taken). Not verified on hardware by HomePower: run Test control first.
"""
from __future__ import annotations
from typing import Any

from ..core.models import Actual, Desired, Mode
from .vendor_modbus import VendorModbusDriver, pct, s16, s32, words32

RC = 0x7C
DURATION_S = 180
LO = "little"
TOP_W = 30000


class SolaxDriver(VendorModbusDriver):
    REFRESH_S = 60.0
    PROBE_HINT = "Is this the inverter's LAN address (or a Modbus-capable dongle's), with Modbus TCP on port 502?"
    QUOTA_NAMES = {
        "soc": ("Battery capacity", "%", "live"), "battery_power": ("Battery power charge", "W", "live"),
        "temp": ("Battery temperature", "°C", "live"), "pv1": ("PV power 1", "W", "live"), "pv2": ("PV power 2", "W", "live"),
        "feedin": ("Measured power (+ export)", "W", "live")}

    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self._sent: tuple[Mode, int] | None = None     # remote control does not read back: what HomePower last sent

    async def _read(self) -> Actual:
        r = await self.inputs(0x0A, 2)
        b = await self.inputs(0x16, 7)                 # 0x16 battery power ... 0x1C SOC
        f = await self.inputs(0x46, 2)
        soc = pct(float(b[6]))
        q: dict[str, Any] = {"soc": soc, "battery_power": s16(b[0]), "temp": s16(b[2]), "pv1": r[0], "pv2": r[1],
                             "feedin": s32(f, 0, LO)}
        self.last_quota = q
        mode, set_w = (self._sent if self._sent else (Mode.AUTO, None))
        return Actual(online=True, soc=soc, power_w=float(q["battery_power"]), pv_w=float(r[0] + r[1]), grid_w=-q["feedin"],
                      mode=mode, set_power_w=set_w, temp_c=float(q["temp"]))

    async def _probe(self) -> dict[str, Any]:
        b = await self.inputs(0x16, 7)
        return {"soc": pct(float(b[6])), "power_w": s16(b[0]), "model": "SolaX Hybrid"}

    async def _command(self, desired: Desired) -> None:
        if desired.mode is Mode.AUTO:
            await self.client.write_multiple(RC, [0] * 13)
            self._sent = None
            return
        w = self.watts(desired, TOP_W)
        ap = w if desired.mode is Mode.CHARGE else -w
        block = [1, 1, *words32(ap, LO), *words32(0, LO), DURATION_S, desired.target_soc or 100, *words32(0, LO),
                 *words32(0, LO), 0]
        await self.client.write_multiple(RC, block)
        self._sent = (desired.mode, 0 if desired.mode is Mode.HOLD else w)
