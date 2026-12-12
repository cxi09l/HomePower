"""Zendure SolarFlow over its local HTTP API (#454): SolarFlow 800 / 800 Plus / 800 Pro, 1600 AC+, 2400 AC+ / AC Pro,
3000 Mix AC+, 4000 Mix AC+ / Mix Pro. No cloud, no account.

  GET  /properties/report   {"sn", "product", "properties": {...}, "packData": [...]}
  POST /properties/write    {"sn": <serial>, "properties": {...}}

  properties: electricLevel (SOC %), outputPackPower (W into the batteries), packInputPower (W out of them), gridInputPower
  (W taken in on its AC side), outputHomePower (W given out on it), solarInputPower (W), hyperTmp (0.1 K), acMode (1 charge
  from the grid, 2 give power out), inputLimit / outputLimit (W), chargeMaxLimit / inverseMaxPower (its own limits, W),
  socSet / minSoc (0.1 %)

Charge = acMode 1 with inputLimit, Discharge = acMode 2 with outputLimit, Hold = acMode 2 at 0 W (its own solar still
charges it). smartMode 1 on every command keeps it in the device's working memory instead of its flash (frequent writes would
wear the flash out). Auto puts back the mode and limits it had before HomePower changed them.

HEMS must be off in the Zendure app: with HEMS on, the device's own loop overrides a setpoint within seconds. HomePower
notices a setpoint changed back behind its back and says so.

The API and its fields are from Zendure's zenSDK documentation and Omnibattery's notes (read for the protocol only, no code
taken). Not verified on hardware by HomePower: run Test control first.
"""
from __future__ import annotations
from typing import Any

from ..core.models import Actual, Desired, Mode
from .local_http import LocalApiError, LocalHttpDriver, num, pct

AC_CHARGE, AC_DISCHARGE = 1, 2


class ZendureDriver(LocalHttpDriver):
    NAME = "the SolarFlow"
    PROBE_HINT = "Is this the SolarFlow's address, and is it on your network (the local API answers on port 80)?"
    QUOTA_NAMES = {
        "electricLevel": ("Battery level", "%", "live"), "outputPackPower": ("Output pack power", "W", "live"),
        "packInputPower": ("Pack input power", "W", "live"), "gridInputPower": ("Grid input power", "W", "live"),
        "outputHomePower": ("Output home power", "W", "live"), "solarInputPower": ("Solar input power", "W", "live"),
        "acMode": ("AC mode", "", "live"), "inputLimit": ("Input limit", "W", "live"), "outputLimit": ("Output limit", "W", "live"),
        "chargeMaxLimit": ("Charge max limit", "W", "info"), "inverseMaxPower": ("Inverse max power", "W", "info"),
        "socSet": ("Target SOC (0.1 %)", "", "live"), "minSoc": ("Minimum SOC (0.1 %)", "", "live"),
        "hyperTmp": ("Hyper temperature (0.1 K)", "", "live")}

    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self._sn: str | None = None
        self._sent: dict[str, int] | None = None
        self._overridden = False          # a setpoint HomePower sent was changed back (HEMS on)

    async def _report(self) -> dict[str, Any]:
        data = await self.get_json("/properties/report")
        props = data.get("properties")
        if not isinstance(props, dict):
            raise LocalApiError("/properties/report answered without its properties")
        self._sn = str(data.get("sn") or "") or self._sn
        return data

    async def _read(self) -> Actual:
        data = await self._report()
        p: dict[str, Any] = data["properties"]
        self.last_quota = {k: v for k, v in p.items() if isinstance(v, (int, float, str)) and not isinstance(v, bool)}
        if self._sent:
            # its own loop (HEMS) took over: the AC mode changed back, or a limit HomePower set was put to 0 (a limit merely
            # trimmed to the device's own maximum is not that)
            self._overridden = any(
                num(p.get(k)) is not None and (num(p.get(k)) != v if k == "acMode" else (v > 0 and num(p.get(k)) == 0))
                for k, v in self._sent.items())
        into, out = num(p.get("outputPackPower")), num(p.get("packInputPower"))
        ac_in, ac_out = num(p.get("gridInputPower")), num(p.get("outputHomePower"))
        tmp = num(p.get("hyperTmp"))
        mode_raw, lim_in, lim_out = num(p.get("acMode")), num(p.get("inputLimit")), num(p.get("outputLimit"))
        mode: Mode | None = None
        set_w: int | None = None
        if mode_raw == AC_CHARGE and lim_in:
            mode, set_w = Mode.CHARGE, int(lim_in)
        elif mode_raw == AC_DISCHARGE:
            mode, set_w = (Mode.DISCHARGE, int(lim_out)) if lim_out else (Mode.HOLD, 0)
        if self._sent is None and self.orig is None and mode is not None:
            mode, set_w = Mode.AUTO, None     # not set by HomePower: the device's own setting
        # (its settings saved but nothing sent since: left over from before a restart, read as it is so it is handed back)
        return Actual(online=True, soc=pct(p.get("electricLevel")),
                      power_w=None if into is None or out is None else into - out,
                      ac_w=None if ac_in is None or ac_out is None else ac_out - ac_in, pv_w=num(p.get("solarInputPower")),
                      mode=mode, set_power_w=set_w, temp_c=None if tmp is None else round((tmp - 2731.5) / 10, 1))

    async def _probe(self) -> dict[str, Any]:
        data = await self._report()
        p = data["properties"]
        mc, md = num(p.get("chargeMaxLimit")), num(p.get("inverseMaxPower"))
        into, out = num(p.get("outputPackPower")), num(p.get("packInputPower"))
        return {"soc": pct(p.get("electricLevel")), "power_w": None if into is None or out is None else into - out,
                "pv_w": num(p.get("solarInputPower")), "model": f"Zendure {data.get('product') or 'SolarFlow'}",
                "serial": self._sn, "max_charge_w": int(mc) if mc else None, "max_discharge_w": int(md) if md else None,
                "min_soc": int(num(p.get("minSoc")) or 0) // 10 or None}

    async def _write(self, props: dict[str, int]) -> None:
        if not self._sn:
            await self._report()
        await self.request("POST", "/properties/write", body={"sn": self._sn, "properties": props})

    async def _command(self, desired: Desired) -> None:
        if desired.mode is Mode.AUTO:
            if self.orig:
                await self._write({**{k: int(v) for k, v in self.orig.items()}, "smartMode": 0})
            self._sent, self._overridden = None, False
            self.remember(None)
            return
        warn = self._overridden
        if self.orig is None:
            p = (await self._report())["properties"]
            self.remember({k: int(num(p.get(k)) or 0) for k in ("acMode", "inputLimit", "outputLimit")})
        w = self.watts(desired)
        sent = {"acMode": AC_CHARGE, "inputLimit": w} if desired.mode is Mode.CHARGE else {"acMode": AC_DISCHARGE, "outputLimit": w}
        await self._write({**sent, "smartMode": 1})
        self._sent = sent
        if warn:
            raise LocalApiError("the SolarFlow changed HomePower's setpoint back by itself: switch HEMS off in the Zendure app "
                                "(with HEMS on, its own loop overrides any setpoint within seconds)")
