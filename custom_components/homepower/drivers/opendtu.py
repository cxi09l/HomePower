"""OpenDTU (and OpenDTU-OnBattery): the open-source radio bridge for Hoymiles microinverters (HM / HMS / HMT: the inverter in
most plug-in solar kits), over its own web API (#497). No cloud. A solar inverter with no battery, read as a smart meter's
solar (core/meters.py).

  GET  /api/livedata/status   {"inverters": [{"serial", "name", "reachable", "producing", "AC": {"0": {"Power": {"v"}}}}],
                               "total": {"Power": {"v": W}, "YieldDay": {"v": Wh}, "YieldTotal": {"v": kWh}}}
  GET  /api/limit/status      {"<serial>": {"limit_relative": %, "max_power": W, "limit_set_status"}}
  POST /api/limit/config      form field data={"serial", "limit_type": 1, "limit_value": %} with the admin login (HTTP basic,
                              user "admin"): limit type 1 is relative and non-persistent (the inverter's working memory, never
                              its EEPROM, which frequent writes would wear out)

Reading needs no login unless "read-only access" is switched off in OpenDTU's security settings; limiting always needs the
admin password. Several inverters on one OpenDTU are one meter: their solar is added up and a limit is shared out by their
size.

The API is from OpenDTU's web API documentation (tbnobody/OpenDTU, read for the protocol only, no code taken). Not verified on
hardware by HomePower.
"""
from __future__ import annotations
from typing import Any

import asyncio
import base64
import json

from .apsystems import _num
from .local_http import err_words

PORT = 80
TIMEOUT_S = 10.0
NON_PERSISTENT_RELATIVE = 1


class OpenDtuError(Exception):
    """Anything that went wrong talking to OpenDTU: shown to the user as it is."""


def _v(node: Any) -> float | None:
    return _num(node.get("v")) if isinstance(node, dict) else None


class OpenDtuClient:
    def __init__(self, session: Any, host: str, port: int = PORT, password: str = "") -> None:
        if ":" in host and not host.startswith("["):     # IPv6 in brackets; a zone (fe80::1%eth0) escaped for the address
            host = "[" + host.replace("%", "%25") + "]"
        self.base = f"http://{host}:{int(port or PORT)}"
        self.session = session
        self.password = password

    def _headers(self) -> dict[str, str]:
        """(the login written out here: aiohttp's own helper for it goes away in its next version; UTF-8, as browsers send it)"""
        out = {"Connection": "close"}
        if self.password:
            out["Authorization"] = "Basic " + base64.b64encode(f"admin:{self.password}".encode()).decode()
        return out

    async def _call(self, method: str, path: str, form: dict[str, str] | None = None) -> Any:
        import aiohttp

        try:
            async with self.session.request(method, self.base + path, data=form, headers=self._headers(),
                                            timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as resp:
                status = resp.status
                body = await resp.json(content_type=None) if status == 200 else None
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise OpenDtuError(f"{path}: {err_words(err)}") from err
        if status == 401:
            raise OpenDtuError(f"OpenDTU refused HomePower's login ({path}): check the admin password")
        if status != 200:
            raise OpenDtuError(f"{path} answered HTTP {status}")
        return body

    async def live(self) -> tuple[float | None, dict[str, Any]]:
        """All its inverters' AC output now (W) and the figures for the meter's details."""
        d = await self._call("GET", "/api/livedata/status")
        if not isinstance(d, dict) or not isinstance(d.get("inverters"), list):
            raise OpenDtuError("/api/livedata/status answered something that is not OpenDTU's API")
        invs = [i for i in d["inverters"] if isinstance(i, dict)]
        got = d.get("total")
        total: dict[str, Any] = got if isinstance(got, dict) else {}
        power = _v(total.get("Power"))
        if power is None:
            each = [_v(((i.get("AC") or {}).get("0") or {}).get("Power")) for i in invs]
            power = sum(w for w in each if w is not None) if any(w is not None for w in each) else None
        info: dict[str, Any] = {"model": "OpenDTU", "inverters": [str(i.get("name") or i.get("serial") or "") for i in invs],
                                "serial": ", ".join(str(i["serial"]) for i in invs if i.get("serial")) or None,
                                "reachable": sum(1 for i in invs if i.get("reachable"))}
        day, life = _v(total.get("YieldDay")), _v(total.get("YieldTotal"))
        if day is not None:
            info["today_kwh"] = round(day / 1000, 3)
        if life is not None:
            info["lifetime_kwh"] = round(life, 2)
        return power, info

    async def limits(self) -> dict[str, tuple[float, float]]:
        """Each inverter's limit now: serial -> (limit %, its most output W)."""
        d = await self._call("GET", "/api/limit/status")
        out: dict[str, tuple[float, float]] = {}
        for serial, v in (d.items() if isinstance(d, dict) else ()):
            if isinstance(v, dict):
                pct, top = _num(v.get("limit_relative")), _num(v.get("max_power"))
                if pct is not None and top:
                    out[str(serial)] = (pct, top)
        return out

    async def set_limit(self, serial: str, pct: float) -> None:
        if not self.password:
            raise OpenDtuError("limiting the output needs OpenDTU's admin password in this meter's settings")
        body = {"serial": serial, "limit_type": NON_PERSISTENT_RELATIVE, "limit_value": round(max(0.0, min(100.0, pct)), 1)}
        got = await self._call("POST", "/api/limit/config", {"data": json.dumps(body)})
        if isinstance(got, dict) and got.get("type") not in (None, "success"):
            raise OpenDtuError(f"OpenDTU did not take the limit: {str(got.get('message') or got.get('type'))[:80]}")
