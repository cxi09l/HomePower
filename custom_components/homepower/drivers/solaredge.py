"""SolarEdge StorEdge / Home Battery behind a SolarEdge inverter, over the inverter's Modbus TCP (#464).

Switch Modbus TCP on in SetApp (Commissioning > Site communication > Modbus TCP, port 1502 by default on newer inverters, 502
on older ones). Unit id 1. 32-bit values (floats and counters) are sent low word first.

  Storage control: 57348 control mode (0 disabled, 1 maximise self-consumption, 2 time of use, 3 backup only, 4 remote
  control), 57349 AC charge policy (0 none, 1 always allowed, 2 fixed energy limit, 3 percent of production), 57354
  remote-control default mode, 57355-56 remote-control command timeout (s), 57357 remote-control command mode (0 off,
  1 charge from excess solar only, 2 charge from solar first, 3 charge from solar and grid, 4 maximise export, 5 discharge
  to match load, 7 maximise self-consumption), 57358-59 charge limit (float, W), 57360-61 discharge limit (float, W)
  Battery 1: 57616 model (text), 57648 serial (text), 57666 rated energy (float, Wh), 57668 / 57670 max charge / discharge
  power (float, W), 57708 average temperature (float, degC), 57716 battery power (float, W, + charging), 57718 / 57722
  lifetime discharged / charged (u64, Wh), 57730 SOH (float, %), 57732 state of energy (float, %)

Control is remote control (4): Hold = charge from excess solar only (it does not discharge), Charge = charge from solar and
grid at a charge limit (AC charging allowed), Discharge = maximise export at a discharge limit. A command runs for its timeout
and then the inverter falls back to the default mode (set to maximise self-consumption), so HomePower asks for an hour and
sends it again every half hour while it holds the battery. These are settings, so a value is written only when it changes.
Auto puts back the control mode, AC charge policy, default mode and timeout the inverter had (kept across a restart).

The registers are from SolarEdge's "Power Control" and storage Modbus notes as the solaredge-modbus-multi integration
defines them (read for the protocol only, no code taken). Not verified on hardware by HomePower: run Test control first.
"""
from __future__ import annotations
from typing import Any

import struct

from ..core.models import Actual, Desired, Mode
from .vendor_modbus import VendorModbusDriver, pct, text, u32, words32

CONTROL, POLICY, DEFAULT, TIMEOUT, COMMAND, CHARGE_LIMIT, DISCHARGE_LIMIT = 57348, 57349, 57354, 57355, 57357, 57358, 57360
REMOTE = 4
CMD_EXCESS_PV, CMD_PV_AND_AC, CMD_EXPORT, CMD_SELF = 1, 3, 4, 7
TIMEOUT_S = 3600
LO = "little"


def f32(regs: list[int], i: int = 0) -> float | None:
    v = struct.unpack(">f", struct.pack(">I", u32(regs, i, LO)))[0]
    return round(v, 3) if v == v and abs(v) < 1e9 else None          # NaN: "not implemented"


def to_f32(value: float) -> list[int]:
    return words32(struct.unpack(">I", struct.pack(">f", float(value)))[0], LO)


def u64(regs: list[int], i: int = 0) -> int:
    return u32(regs, i, LO) | (u32(regs, i + 2, LO) << 32)


class SolarEdgeDriver(VendorModbusDriver):
    PORT = 1502
    REFRESH_S = 1800.0
    PROBE_HINT = ("Is Modbus TCP switched on in SetApp (Commissioning > Site communication > Modbus TCP), and is the port "
                  "right (1502 on newer inverters, 502 on older ones)? A battery must be connected to the inverter.")
    QUOTA_NAMES = {
        "soe": ("Battery state of energy", "%", "live"), "soh": ("Battery state of health", "%", "live"),
        "battery_power": ("Battery DC power (+ charging)", "W", "live"), "temp": ("Battery average temperature", "°C", "live"),
        "charged": ("Battery imported energy", "kWh", "live"), "discharged": ("Battery exported energy", "kWh", "live"),
        "control_mode": ("Storage control mode", "", "live"), "ac_policy": ("AC charge policy", "", "live"),
        "command_mode": ("Storage command mode", "", "live"), "charge_limit": ("Storage charge limit", "W", "live"),
        "discharge_limit": ("Storage discharge limit", "W", "live")}

    async def _read(self) -> Actual:
        b = await self.holding(57708, 26)                # 57708 temp ... 57732-33 SOE
        s = await self.holding(CONTROL, 14)              # 57348 ... 57361
        soe, soh = pct(f32(b, 24)), f32(b, 22)
        q: dict[str, Any] = {"soe": soe, "soh": soh, "battery_power": f32(b, 8), "temp": f32(b, 0),
                             "discharged": u64(b, 10) / 1000, "charged": u64(b, 14) / 1000, "control_mode": s[0],
                             "ac_policy": s[1], "command_mode": s[9], "charge_limit": f32(s, 10), "discharge_limit": f32(s, 12)}
        mode: Mode = Mode.AUTO
        set_w: int | None = None
        if s[0] == REMOTE:
            if s[9] == CMD_EXCESS_PV:
                mode, set_w = Mode.HOLD, 0
            elif s[9] == CMD_PV_AND_AC:
                mode, set_w = Mode.CHARGE, int(q["charge_limit"] or 0)
            elif s[9] == CMD_EXPORT:
                mode, set_w = Mode.DISCHARGE, int(q["discharge_limit"] or 0)
        self.last_quota = q
        return Actual(online=True, soc=soe, power_w=q["battery_power"], mode=mode, set_power_w=set_w, temp_c=q["temp"],
                      soh=soh if soh is not None and 0 < soh <= 100 else None, own_kwh=(q["charged"], q["discharged"]))

    async def _probe(self) -> dict[str, Any]:
        b = await self.holding(57708, 26)
        info = await self.optional(self.holding, 57616, 56)          # model, version, serial, address, rated energy, limits
        out: dict[str, Any] = {"soc": pct(f32(b, 24)), "power_w": f32(b, 8), "model": "SolarEdge battery"}
        if info:
            rated, mc, md = f32(info, 50), f32(info, 52), f32(info, 54)
            out.update(model=text(info[:16]) or "SolarEdge battery", serial=text(info[32:48]),
                       capacity_wh=int(rated) if rated else None, max_charge_w=int(mc) if mc else None,
                       max_discharge_w=int(md) if md else None)
        return out

    async def _set(self, cur: list[int], addr: int, values: list[int]) -> None:
        """Write a setting only when it differs from what the inverter holds (they are kept in its memory)."""
        i = addr - CONTROL
        if cur[i:i + len(values)] != values:
            await self.client.write_multiple(addr, values)

    async def _command(self, desired: Desired) -> None:
        cur = await self.holding(CONTROL, 14)
        if desired.mode is Mode.AUTO:
            o = self.orig or {}
            if cur[0] == REMOTE:                                     # only ever undo remote control (HomePower's)
                for addr, key in ((POLICY, "policy"), (DEFAULT, "default")):
                    if isinstance(o.get(key), int):
                        await self._set(cur, addr, [o[key]])
                if isinstance(o.get("timeout"), int):
                    await self._set(cur, TIMEOUT, words32(o["timeout"], LO))
                back = o.get("control")
                await self._set(cur, CONTROL, [back if isinstance(back, int) and back != REMOTE else 1])
            self.remember(None)
            return
        if self.orig is None and cur[0] != REMOTE:
            self.remember({"control": cur[0], "policy": cur[1], "default": cur[6], "timeout": u32(cur, 7, LO)})
        await self._set(cur, CONTROL, [REMOTE])                     # first: the remote-control registers apply only in it
        w = self.watts(desired)
        if desired.mode is Mode.CHARGE:
            await self._set(cur, POLICY, [1])                       # AC charging allowed while HomePower charges it
            await self._set(cur, CHARGE_LIMIT, to_f32(w))
        elif desired.mode is Mode.DISCHARGE:
            await self._set(cur, DISCHARGE_LIMIT, to_f32(w))
        await self._set(cur, DEFAULT, [CMD_SELF])
        await self.client.write_multiple(TIMEOUT, words32(TIMEOUT_S, LO))     # (always: it restarts the command's clock)
        await self._set(cur, COMMAND, [{Mode.HOLD: CMD_EXCESS_PV, Mode.CHARGE: CMD_PV_AND_AC}.get(desired.mode, CMD_EXPORT)])
