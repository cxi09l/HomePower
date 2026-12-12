"""Sunsynk hybrid inverters (and the Deye hybrids they are built on) over Modbus TCP, through a gateway on the inverter's
RS485 port (an Elfin-EW11, mbusd, a USR-TCP232...) (#468).

Port 502 on most gateways, unit id 1. Holding registers (FC03); writes FC16. The single-phase and the three-phase
(low-voltage) hybrids use different maps; register 0 says which (the "model" setting can force one). High-voltage
three-phase models use a third map and are refused.

  single-phase  three-phase
  184           588           battery SOC (%)
  190           590           battery power (i16, W, + discharging)
  183           587           battery voltage (0.01 V)
  182           586           battery temperature (0.1 degC, + 100 offset)
  169           625           grid power (i16, W, + import)
  178           653           load power (i16, W)
  186, 187      672, 673      PV1, PV2 power (W)
  72-73, 74-75  516-17, 518-19 lifetime battery charge / discharge (low word first, 0.1 kWh)
  250-255       148-153       program 1-6 start time (HHMM)
  256-261       154-159       program 1-6 power (W: the most the battery gives in that slot)
  268-273       166-171       program 1-6 capacity (SOC % the slot keeps the battery at or above)
  274-279       172-177       program 1-6 flags: bit 0 charge from the grid, bit 1 from the generator, sell (0x40 / 0x20)
  244           142           load limit ("work mode": 0 selling first / allow export, 1 zero export to load, 2 to CT)
  248 bit 0     146 bit 0     use timer (the program slots apply); three-phase: bits 1-7 each weekday, Monday first
  232 bit 0     130           grid charge enabled
  230           128           grid charge current (A)
  3-7                         serial (text)       22-24 the inverter's clock (YY MM / DD hh / mm ss, a byte each)

There is no plain power setpoint: HomePower rewrites the program slot in force on the inverter's own clock (as the inverter's
schedule works), and only what has to change is written (these are settings in the inverter's memory):
  Hold      the slot's capacity = the charge level now, grid charging off for it: the battery does not discharge below where it is
  Charge    the slot's capacity = the target, grid charging on for it, the grid charge current for the power asked
  Discharge load limit "selling first", the slot's power = the power asked, its capacity = the reserve, selling on
  Auto      every register HomePower changed goes back as it was: saved before the first change, kept over a restart
When the time passes into another slot while HomePower holds the battery, the slot it had changed goes back to the user's own
and the new one is set.

One Modbus client at a time on RS485: the Sunsynk/Deye add-on or a Solarman integration must not write at the same time.
The registers are from kellerza/sunsynk (MIT) and Deye's Modbus document. Not verified on hardware by HomePower: run Test
control first, and check the program slots in the inverter's menu.
"""
from __future__ import annotations
from typing import Any

import datetime as dt
import math

from ..core.models import Actual, Desired, Mode
from .vendor_modbus import VendorModbusDriver, pct, s16, text, u32

MAPS: dict[str, dict[str, Any]] = {
    "single": {"soc": 184, "power": 190, "volt": 183, "temp": 182, "grid": 169, "load": 178, "pv": (186, 187), "charged": 72,
               "discharged": 74, "time": 250, "ppow": 256, "pcap": 268, "pflag": 274, "sell": 0x40, "load_limit": 244,
               "timer": 248, "grid_en": 232, "grid_amps": 230, "block": 230},
    "three": {"soc": 588, "power": 590, "volt": 587, "temp": 586, "grid": 625, "load": 653, "pv": (672, 673), "charged": 516,
              "discharged": 518, "time": 148, "ppow": 154, "pcap": 166, "pflag": 172, "sell": 0x20, "load_limit": 142,
              "timer": 146, "grid_en": 130, "grid_amps": 128, "block": 128},
}
BLOCK = 50                                  # the settings block: grid charge current ... program 6 flags
SINGLE_TYPES = {0x0002, 0x0003, 0x0004, 0x0103}
THREE_TYPES = {0x0005, 0x0500}
HV_TYPES = {0x0006, 0x0601, 0x0602}
MAX_AMPS = 185
LO = "little"


def slot_now(times: list[int], hhmm: int) -> int:
    """The program slot (0-5) in force at hhmm: the last whose start is at or before it, round the clock."""
    starts = sorted(range(6), key=lambda i: times[i])
    current = starts[-1]                    # before the first start of the day: the last slot of the day before
    for i in starts:
        if times[i] <= hhmm:
            current = i
    return current


class SunsynkDriver(VendorModbusDriver):
    PROBE_HINT = ("Is this the address of the gateway on the inverter's RS485 port (port 502, unit id 1), and is nothing else "
                  "(the Sunsynk add-on, a Solarman integration) writing to the inverter at the same time?")
    QUOTA_NAMES = {
        "soc": ("Battery SOC", "%", "live"), "battery_power": ("Battery power (+ discharging)", "W", "live"),
        "battery_voltage": ("Battery voltage", "V", "live"), "battery_temp": ("Battery temperature", "°C", "live"),
        "grid": ("Grid power (+ import)", "W", "live"), "load": ("Load power", "W", "live"), "pv1": ("PV1 power", "W", "live"),
        "pv2": ("PV2 power", "W", "live"), "charged": ("Total battery charge", "kWh", "live"),
        "discharged": ("Total battery discharge", "kWh", "live"), "slot": ("Program in force", "", "live"),
        "load_limit": ("Load limit", "", "live"), "use_timer": ("Use timer", "", "live")}

    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self._family: str | None = {"single": "single", "three": "three"}.get(str(self.conn.get("model") or ""))

    async def _detect(self) -> str:
        if self._family is None:
            kind = (await self.holding(0, 1))[0]
            if kind in HV_TYPES:
                raise ValueError("this is a high-voltage three-phase inverter: its register map is not supported yet")
            self._family = "three" if kind in THREE_TYPES else "single"
        return self._family

    def _m(self) -> dict[str, Any]:
        return MAPS[self._family or "single"]

    async def _settings(self) -> list[int]:
        return await self.holding(self._m()["block"], BLOCK)

    async def _when(self) -> tuple[int, int]:
        """The inverter's own time as (HHMM, weekday 0 = Monday): its schedule runs on it; this machine's if it cannot be read."""
        r = await self.optional(self.holding, 22, 3)
        if r and 0 <= (r[1] & 0xFF) < 24 and 0 <= (r[2] >> 8) < 60:
            try:
                day = dt.date(2000 + (r[0] >> 8), r[0] & 0xFF, r[1] >> 8).weekday()
            except ValueError:
                day = dt.date.today().weekday()
            return (r[1] & 0xFF) * 100 + (r[2] >> 8), day
        now = dt.datetime.now()
        return now.hour * 100 + now.minute, now.weekday()

    async def _clock(self) -> int:
        return (await self._when())[0]

    async def _flow(self) -> dict[str, Any]:
        m = self._m()

        async def one(addr: int) -> list[int]:
            return await self.holding(addr, 1)
        return {"soc": pct(float((await one(m["soc"]))[0])), "battery_power": s16((await one(m["power"]))[0]),
                "battery_voltage": (await one(m["volt"]))[0] / 100, "battery_temp": round((await one(m["temp"]))[0] / 10 - 100, 1),
                "grid": s16((await one(m["grid"]))[0]), "load": s16((await one(m["load"]))[0]),
                "pv1": (await one(m["pv"][0]))[0], "pv2": (await one(m["pv"][1]))[0],
                "charged": u32(await self.holding(m["charged"], 2), 0, LO) / 10,
                "discharged": u32(await self.holding(m["discharged"], 2), 0, LO) / 10}

    async def _read(self) -> Actual:
        await self._detect()
        q = await self._flow()
        m, regs = self._m(), await self._settings()
        b = m["block"]
        times = regs[m["time"] - b:m["time"] - b + 6]
        slot = slot_now(times, await self._clock())
        q.update(slot=slot + 1, load_limit={0: "selling first", 1: "zero export to load", 2: "zero export to CT"}.get(
            regs[m["load_limit"] - b], regs[m["load_limit"] - b]), use_timer="on" if regs[m["timer"] - b] & 1 else "off")
        self.last_quota = q
        held = (self.orig or {}).get("held")
        mode: Mode = Mode.AUTO
        set_w: int | None = None
        if self.orig:
            if isinstance(held, dict) and held.get("slot") == slot and held.get("mode") in ("hold", "charge", "discharge"):
                mode, set_w = Mode(held["mode"]), int(held.get("watts") or 0)
            else:
                # the time has passed into another slot (or what was held is unreadable): the user's own settings go back now,
                # and reading Auto makes the controller send its command again for the slot in force
                await self._command(Desired(Mode.AUTO))
        return Actual(online=True, soc=q["soc"], power_w=-float(q["battery_power"]), grid_w=float(q["grid"]),
                      pv_w=float(q["pv1"] + q["pv2"]), load_w=float(q["load"]), mode=mode, set_power_w=set_w,
                      temp_c=q["battery_temp"], own_kwh=(q["charged"], q["discharged"]))

    async def _probe(self) -> dict[str, Any]:
        fam = await self._detect()
        q = await self._flow()
        sn = await self.optional(self.holding, 3, 5)
        return {"soc": q["soc"], "power_w": -q["battery_power"], "grid_w": q["grid"], "pv_w": q["pv1"] + q["pv2"],
                "load_w": q["load"], "model": "Sunsynk / Deye hybrid (" + ("single-phase" if fam == "single" else "three-phase") + ")",
                "serial": text(sn) if sn else None}

    async def _command(self, desired: Desired) -> None:
        await self._detect()
        m, regs = self._m(), await self._settings()
        b = m["block"]
        kept = self.orig or {}
        own: dict[int, int] = {int(k): int(v) for k, v in (kept.get("regs") or {}).items()}
        touched = {int(a) for a in (kept.get("touched") or []) if str(a).isdigit() and int(a) in own}
        # first: what HomePower changed back as the user had it (only that: a setting changed in the inverter's menu meanwhile
        # is the user's, and stays)
        want: dict[int, int] = {a: own[a] for a in touched}
        if desired.mode is Mode.AUTO:
            await self._write(regs, b, want)
            self.remember(None)
            return
        if not own:                                                # the user's own settings, before the first change
            own = {b + i: regs[i] for i in range(BLOCK)}
        times = regs[m["time"] - b:m["time"] - b + 6]
        hhmm, weekday = await self._when()
        slot = slot_now(times, hhmm)
        cap, flag, ppow = m["pcap"] + slot, m["pflag"] + slot, m["ppow"] + slot
        watts = self.watts(desired)
        flow = self.last_quota if "soc" in self.last_quota else await self._flow()      # (a command before the first read)
        # the program slots must apply: Use Timer on, and on the three-phase models today's own bit too (bits 1-7, Monday on)
        want[m["timer"]] = own[m["timer"]] | 1 | ((1 << (weekday + 1)) if self._family == "three" else 0)
        if desired.mode is Mode.HOLD:
            soc = flow.get("soc")
            want[cap] = max(int(math.ceil(soc)) if soc is not None else own[cap], self.config.caps.min_soc)
            want[flag] = own[flag] & ~1
        elif desired.mode is Mode.CHARGE:
            volts = flow.get("battery_voltage") or 50.0
            want[cap] = int(desired.target_soc or 100)
            want[flag] = own[flag] | 1
            want[m["grid_en"]] = own[m["grid_en"]] | 1
            want[m["grid_amps"]] = max(1, min(MAX_AMPS, int(math.ceil(watts / max(volts, 10.0)))))
        else:
            want[m["load_limit"]] = 0                              # selling first
            want[ppow] = watts
            want[cap] = int(desired.reserve_soc if desired.reserve_soc is not None else max(self.config.caps.min_soc, 10))
            want[flag] = (own[flag] & ~1) | m["sell"]
        touched |= {a for a, v in want.items() if v != own.get(a)}
        self.remember({"regs": {str(k): v for k, v in own.items()}, "touched": sorted(touched),
                       "held": {"slot": slot, "mode": desired.mode.value, "watts": 0 if desired.mode is Mode.HOLD else watts}})
        await self._write(regs, b, want)

    async def _write(self, regs: list[int], b: int, want: dict[int, int]) -> None:
        """Only what differs from what the inverter holds (its settings memory wears with every write)."""
        for addr in sorted(want):
            i = addr - b
            if 0 <= i < BLOCK and regs[i] != want[addr]:
                await self.client.write_multiple(addr, [want[addr] & 0xFFFF])
