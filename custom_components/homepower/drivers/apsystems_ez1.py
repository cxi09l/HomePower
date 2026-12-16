"""APsystems EZ1 microinverter (EZ1-M, EZ1-H, EZ1-D...: the inverter in many plug-in solar kits) over its own local HTTP API
(#496). No cloud, no account; a solar inverter with no battery, read as a smart meter's solar (core/meters.py).

Switch "Local Mode" on in the AP EasyPower app first: the API answers only then. Port 8050.

  GET /getDeviceInfo   deviceId, devVer, minPower / maxPower (W: the range its output limit takes)
  GET /getOutputData   p1 / p2 (W, each panel input now), e1 / e2 (kWh today), te1 / te2 (kWh lifetime)
  GET /getMaxPower     {"maxPower": "<W>"}: the output limit it holds now
  GET /setMaxPower?p=<W>   the output limit (minPower-maxPower). On current firmware it is kept in working memory only; older
                       firmware writes it to flash every time, so HomePower changes it seldom (core/curtail.py)

Every answer is {"data": {...}, "message": "SUCCESS", "deviceId": ...}.

The API is from APsystems' EZ1 local API manual and the apsystems-ez1 library Home Assistant's own APsystems integration uses
(read for the protocol only, no code taken). Not verified on hardware by HomePower.
"""
from __future__ import annotations
from typing import Any

import asyncio

from .apsystems import _num
from .local_http import err_words

PORT = 8050
TIMEOUT_S = 10.0
MIN_W, MAX_W = 30, 800            # the limit's range when the inverter does not say its own


class Ez1Error(Exception):
    """Anything that went wrong talking to the EZ1: shown to the user as it is."""


class Ez1Client:
    def __init__(self, session: Any, host: str, port: int = PORT) -> None:
        if ":" in host and not host.startswith("["):     # IPv6 in brackets; a zone (fe80::1%eth0) escaped for the address
            host = "[" + host.replace("%", "%25") + "]"
        self.base = f"http://{host}:{int(port or PORT)}"
        self.session = session

    async def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        import aiohttp

        try:
            # (a fresh connection each time: small embedded web servers drop kept-alive connections without saying so)
            async with self.session.get(self.base + path, params=params, headers={"Connection": "close"},
                                        timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as resp:
                if resp.status != 200:
                    raise Ez1Error(f"{path} answered HTTP {resp.status}")
                body = await resp.json(content_type=None)
        except Ez1Error:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise Ez1Error(f"{path}: {err_words(err)}. Is Local Mode switched on in the AP EasyPower app?") from err
        if not isinstance(body, dict):
            raise Ez1Error(f"{path} answered something that is not the EZ1's API")
        if body.get("message") not in (None, "SUCCESS"):
            raise Ez1Error(f"{path}: the EZ1 answered {str(body.get('message'))[:80]!r}")
        data = body.get("data", body)
        if not isinstance(data, dict):
            raise Ez1Error(f"{path} answered without its data")
        return data

    async def output(self) -> tuple[float | None, dict[str, Any]]:
        """Its output now (W, both panel inputs) and its figures for the meter's details."""
        d = await self.get("/getOutputData")
        p1, p2 = _num(d.get("p1")), _num(d.get("p2"))
        power = None if p1 is None and p2 is None else (p1 or 0.0) + (p2 or 0.0)
        info: dict[str, Any] = {"input_w": [p1, p2]}
        e1, e2, t1, t2 = (_num(d.get(k)) for k in ("e1", "e2", "te1", "te2"))
        if e1 is not None or e2 is not None:
            info["today_kwh"] = round((e1 or 0.0) + (e2 or 0.0), 3)
        if t1 is not None or t2 is not None:
            info["lifetime_kwh"] = round((t1 or 0.0) + (t2 or 0.0), 2)
        return power, info

    async def device(self) -> dict[str, Any]:
        d = await self.get("/getDeviceInfo")
        lo, hi = _num(d.get("minPower")), _num(d.get("maxPower"))
        return {"model": "APsystems EZ1", "serial": str(d.get("deviceId") or "") or None, "firmware": str(d.get("devVer") or "") or None,
                "min_w": int(lo) if lo and lo > 0 else MIN_W, "max_w": int(hi) if hi and hi > 0 else MAX_W}

    async def limit(self) -> int | None:
        """The output limit it holds now (W); None when the answer names none."""
        v = _num((await self.get("/getMaxPower")).get("maxPower"))
        return None if v is None else int(round(v))

    async def set_limit(self, watts: int) -> None:
        await self.get("/setMaxPower", {"p": int(watts)})
