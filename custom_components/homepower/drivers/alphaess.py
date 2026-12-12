"""AlphaESS SMILE (and the Zinvolt Base, a rebranded AlphaESS on the same map) over Modbus TCP (#465).

  * Port 502, unit id 85 (0x55) by default; holding registers (FC03); control is one FC16 write to the dispatch block.
  * It takes a single Modbus client (a second is refused) and refuses connections for a while after rapid reconnects: the
    connection is kept open (see VendorModbusDriver).

  0x0100-0x012D battery: 0x0102 SOC (0.1 %), 0x0110 hottest cell (0.1 degC), 0x0119 capacity (0.1 kWh), 0x011B SOH
                (0.1 %), 0x0120 / 0x0122 lifetime charged / discharged (u32, 0.1 kWh), 0x0126 battery power (W, + out),
                0x012C / 0x012D the battery's own max charge / discharge power now (W)
  0x040C-0D     the inverter's AC power (i32, W, + out)
  0x0743-0x074A serial number (ASCII)
  0x0880-0x088A dispatch: start (1/0), active power (u32, 32000 + W: above 32000 discharges, below charges), reactive
                power (same offset), mode (2 = to an SOC), SOC (0.392 % a step: 255 = 100 %), duration (u32, s), energy
                flow (255), PV switch (0)

A dispatch runs for its duration and then the unit goes back to its own energy management by itself: HomePower sends it
for DISPATCH_S and sends it again every REFRESH_S while it holds the battery, so if Home Assistant stops the battery is
back on its own within minutes. Auto stops the dispatch (start 0).

The registers, their scales and signs are from AlphaESS's Modbus document as Omnibattery's notes describe them (GPL-3.0,
read for the protocol only, no code taken). Not verified on hardware by HomePower: run Test control first.
"""
from __future__ import annotations
from typing import Any

from ..core.models import Actual, Desired, Mode
from .vendor_modbus import VendorModbusDriver, pct, s16, s32, text, u32

BATTERY, BATTERY_LEN = 0x0100, 46
INVERTER, INVERTER_LEN = 0x0400, 29
SERIAL = 0x0743
DISPATCH = 0x0880
OFFSET = 32000
SOC_STEP = 0.392
MODE_SOC = 2
DISPATCH_S = 300
TOP_W = 30000                       # what the dispatch register takes either side of its offset


def dispatch_block(wire_w: int, soc: float, seconds: int) -> list[int]:
    """The 11-register dispatch: wire_w + discharges, - charges."""
    p = OFFSET + int(wire_w)
    return [1, p >> 16, p & 0xFFFF, 0, OFFSET, MODE_SOC, max(0, min(255, round(soc / SOC_STEP))),
            seconds >> 16, seconds & 0xFFFF, 255, 0]


class AlphaEssDriver(VendorModbusDriver):
    UNIT = 85
    REFRESH_S = 60.0
    PROBE_HINT = ("Is the battery's Modbus TCP reachable on this address (port 502, unit id 85)? It takes one Modbus client "
                  "at a time: switch off any other integration that reads it over Modbus.")
    QUOTA_NAMES = {
        "soc": ("Battery SOC", "%", "live"), "soh": ("Battery SOH", "%", "live"),
        "battery_power": ("Battery power (+ discharging)", "W", "live"), "ac_power": ("AC power (+ out)", "W", "live"),
        "max_cell_temp": ("Max cell temperature", "°C", "live"), "capacity": ("Battery capacity", "kWh", "info"),
        "charged": ("Total charge energy", "kWh", "live"), "discharged": ("Total discharge energy", "kWh", "live"),
        "bms_max_charge": ("BMS max charge power", "W", "live"), "bms_max_discharge": ("BMS max discharge power", "W", "live"),
        "dispatch_start": ("Dispatch start", "", "live"), "dispatch_power": ("Dispatch power (+ discharging)", "W", "live"),
        "dispatch_soc": ("Dispatch SOC target", "%", "live")}

    async def _read(self) -> Actual:
        b = await self.holding(BATTERY, BATTERY_LEN)
        inv = await self.holding(INVERTER, INVERTER_LEN)
        d = await self.optional(self.holding, DISPATCH, 11)
        soc, soh = pct(b[0x02] / 10), b[0x1B] / 10
        bat, ac = s16(b[0x26]), s32(inv, 0x0C)
        q: dict[str, Any] = {"soc": soc, "soh": soh, "battery_power": bat, "ac_power": ac, "max_cell_temp": s16(b[0x10]) / 10,
                             "capacity": b[0x19] / 10, "charged": u32(b, 0x20) / 10, "discharged": u32(b, 0x22) / 10,
                             "bms_max_charge": b[0x2C], "bms_max_discharge": b[0x2D]}
        mode: Mode | None = None
        set_w: int | None = None
        if d is not None:
            wire = u32(d, 1) - OFFSET
            q.update(dispatch_start=d[0], dispatch_power=wire, dispatch_soc=round(d[6] * SOC_STEP))
            if d[0] != 1:
                mode = Mode.AUTO
            else:
                mode, set_w = (Mode.HOLD, 0) if abs(wire) < 5 else ((Mode.DISCHARGE if wire > 0 else Mode.CHARGE), abs(wire))
        self.last_quota = q
        return Actual(online=True, soc=soc, power_w=-bat, ac_w=ac, mode=mode, set_power_w=set_w, temp_c=q["max_cell_temp"],
                      soh=soh if 0 < soh <= 100 else None, own_kwh=(q["charged"], q["discharged"]),
                      avail_charge_w=b[0x2C], avail_discharge_w=b[0x2D])

    async def _probe(self) -> dict[str, Any]:
        b = await self.holding(BATTERY, BATTERY_LEN)
        sn = await self.optional(self.holding, SERIAL, 8)
        cap = b[0x19] * 100
        return {"soc": pct(b[0x02] / 10), "power_w": -s16(b[0x26]), "model": "AlphaESS SMILE",
                "serial": text(sn) if sn else None, "capacity_wh": cap or None,
                "max_charge_w": b[0x2C] or None, "max_discharge_w": b[0x2D] or None}

    async def _command(self, desired: Desired) -> None:
        if desired.mode is Mode.AUTO:
            await self.client.write_multiple(DISPATCH, [0])               # stop: back to its own energy management
            return
        w = self.watts(desired, TOP_W)
        wire = -w if desired.mode is Mode.CHARGE else w
        soc = (desired.target_soc or 100) if desired.mode is Mode.CHARGE else (
            desired.reserve_soc if desired.reserve_soc is not None else max(10, self.config.caps.min_soc))
        await self.client.write_multiple(DISPATCH, dispatch_block(wire, soc, DISPATCH_S))
