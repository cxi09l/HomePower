"""Anker's cloud, with the Anker app's login: reads the schedules set in the app (core/anker_app.py has the formats) (#554).

The app's own read requests, and when a slot is changed on the Schedules tab its save request (#613). The password is sent encrypted (AES-256-CBC with a key agreed
by ECDH with Anker's public key), as the app does; the token got for it lasts about a month and is kept, so a restart of
Home Assistant does not log in again. How to log in was worked out by the community's anker-solix-api (MIT)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import math
import time
from collections.abc import Callable
from typing import Any

import aiohttp

from ..core import anker_app as app

TIMEOUT_S = 20
TOKEN_SPARE_S = 3600
SHOWN_TRIES, SHOWN_WAIT_S = 4, 2                           # a change saved is read back, until it shows
ANKER_PUBLIC_KEY = ("04c5c00c4f8d1197cc7c3167c52bf7acb054d722f0ef08dcd7e0883236e0d72a38"
                    "68d9750cb47fa4619248f3d83f0f662671dadc6e2d31c2f41db0161651c7c076")
REFUSED = {26108, 26156}                                   # the email address or password is wrong
NEEDS_CODE = {26050, 26051, 26052, 26053, 26054, 26055}    # it wants a verification code
TOO_MANY = 100053                                          # too many failed logins: refused for a day
OLD_TOKEN = {401, 403, 26084}                              # (26084: another login replaced the token)
BUSY = 21105


class _TokenError(app.AnkerError):
    """The token is no longer accepted: log in again."""


def encrypt_password(password: str) -> tuple[str, str]:
    """(our public key, the password encrypted with the key shared with Anker)."""
    from cryptography.hazmat.primitives import padding, serialization       # (one of Home Assistant's own requirements)
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    mine = ec.generate_private_key(ec.SECP256R1())
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), bytes.fromhex(ANKER_PUBLIC_KEY)))
    enc, pad = Cipher(algorithms.AES(shared), modes.CBC(shared[:16])).encryptor(), padding.PKCS7(128).padder()
    sealed = enc.update(pad.update(password.encode()) + pad.finalize()) + enc.finalize()
    public = mine.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return public.hex(), base64.b64encode(sealed).decode()


def _number(value: Any) -> float:
    try:
        got = float(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return got if math.isfinite(got) else 0.0


class AnkerCloud:
    def __init__(self, session: aiohttp.ClientSession, email: str, password: str, *, server: str = "eu", country: str = "GB",
                 offset_s: int = 0, auth: dict[str, Any] | None = None, on_auth: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.session, self.email, self.password = session, email, password
        self.base, self.country, self.offset_s = app.SERVERS[server], country, offset_s
        self.auth, self.on_auth = auth or {}, on_auth

    def _headers(self) -> dict[str, str]:
        sign, mins = "-" if self.offset_s < 0 else "+", abs(self.offset_s) // 60
        out = {"content-type": "application/json", "model-type": "DESKTOP", "app-name": "anker_power", "os-type": "android",
               "country": self.country, "timezone": f"GMT{sign}{mins // 60:02d}:{mins % 60:02d}"}
        if self.auth.get("token"):
            out.update({"x-auth-token": str(self.auth["token"]), "gtoken": str(self.auth.get("gtoken") or "")})
        return out

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            async with self.session.post(f"{self.base}/{path}", json=body, headers=self._headers(),
                                         timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as resp:
                status = resp.status
                try:
                    data = await resp.json(content_type=None)
                except ValueError:
                    data = None
        except asyncio.TimeoutError as err:
            raise app.AnkerError("no answer from Anker's cloud") from err
        except aiohttp.ClientError as err:
            raise app.AnkerError(f"could not reach Anker's cloud ({type(err).__name__})") from err
        answer: dict[str, Any] = data if isinstance(data, dict) else {}
        code = int(_number(answer.get("code")))
        if code in REFUSED:
            raise app.AnkerAuthError("Anker refused the email address or password")
        if code in NEEDS_CODE:
            raise app.AnkerAuthError("Anker asks for a verification code for this login, which HomePower cannot give")
        if code == TOO_MANY:
            raise app.AnkerAuthError("Anker blocked the login after too many failed tries: try again in 24 hours")
        if status in OLD_TOKEN or code in OLD_TOKEN:
            raise _TokenError("Anker's cloud refused the request")
        if status == 429:
            raise app.AnkerError("Anker's cloud asked HomePower to slow down (too many requests)")
        if status >= 500 or code == BUSY:
            raise app.AnkerError(f"Anker's cloud is not working just now ({code or status})")
        if status >= 400 or code:
            raise app.AnkerNoPlan(f"Anker's cloud answered {code or status}")
        if "code" not in answer:               # a web page, say (maintenance, a Wi-Fi sign-in): not a login refused, so tried again
            raise app.AnkerError("what answered was not Anker's cloud")
        got = answer.get("data")
        if not isinstance(got, dict):
            raise app.AnkerNoPlan("Anker's cloud gave no data")
        return got

    async def login(self) -> None:
        self.auth = {}
        public, sealed = encrypt_password(self.password)
        try:
            data = await self._post("passport/login", {
                "ab": self.country, "client_secret_info": {"public_key": public}, "enc": 0, "email": self.email, "password": sealed,
                "time_zone": self.offset_s * 1000, "transaction": str(int(time.time() * 1000))})
        except (_TokenError, app.AnkerNoPlan) as err:        # (a login refused some other way: never tried over and over)
            raise app.AnkerAuthError(f"Anker did not accept the login ({err})") from err
        token, user = data.get("auth_token"), data.get("user_id")
        if not token or not user:
            raise app.AnkerAuthError("Anker did not accept the login (check that it works in the Anker app)")
        # gtoken: the MD5 of the user's id, which Anker's requests carry beside the token (it protects no secret)
        self.auth = {"token": str(token), "gtoken": hashlib.md5(str(user).encode(), usedforsecurity=False).hexdigest(),
                     "expires": _number(data.get("token_expires_at")) or time.time() + 86400}
        if self.on_auth is not None:
            self.on_auth(self.auth)

    async def ask(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        """A request: logged in first when there is no token, and once more when the one kept is refused."""
        fresh = not self.auth.get("token") or time.time() > _number(self.auth.get("expires")) - TOKEN_SPARE_S
        if fresh:
            await self.login()
        try:
            return await self._post(path, body)
        except _TokenError:
            if fresh:
                raise
        await self.login()
        return await self._post(path, body)

    async def sites(self) -> list[app.Site]:
        """The account's sites, each with the schedule its battery has in the app."""
        found = app.sites(await self.ask(app.SITES, {}))
        for s in found:
            try:
                if s.x1:
                    got = await self.ask(app.X1_COMMAND, {"station_id": s.site_id, "accuracy": 5})
                    s.plan, s.rate_plan = app.x1_plan(got), got.get("utility_rate_plan")
                else:
                    await self._ems_mode(s)
            except app.AnkerNoPlan:                       # a site with no battery of these kinds (a charger...)
                s.plan = None
        return found

    async def _ems_mode(self, s: app.Site) -> dict[str, Any]:
        # scenario 2: the id is a site's; region 2: as the app sends it
        got = await self.ask(app.EMS_MODE, {"identifier_id": s.site_id, "scenario_type": 2, "region_type": 2})
        s.plan = app.solarbank_plan(got)
        return got

    async def change_slot(self, s: app.Site, raw: dict[str, Any], max_w: int) -> None:
        """Change one slot (app.change_slot) of the schedule as it is in the cloud now, and read it back. ValueError when it cannot be."""
        now = await self._ems_mode(s)
        if not s.editable:
            raise ValueError("the Anker app no longer has this battery in its custom mode, so its schedule is not in use")
        info = app.change_slot(now.get("custom_rate_plan_info"), raw, max_w)
        want = app.solarbank_plan({**now, "custom_rate_plan_info": info})
        if s.plan == want:
            return                                        # (nothing to change)
        await self.ask(app.SET_EMS_MODE, app.save_body(s.site_id, now, info))
        for n in range(SHOWN_TRIES):
            if n:
                await asyncio.sleep(SHOWN_WAIT_S)
            await self._ems_mode(s)
            if s.plan == want:
                return
        raise app.AnkerError("Anker's cloud took the change but does not show it: check the schedule in the Anker app")
