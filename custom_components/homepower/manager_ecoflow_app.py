"""The EcoFlow app's schedules on the Schedules and Plan tabs (#558): the app's login, reading the batteries' tasks at every start and
every half hour, and changing one when asked from the Schedules tab (checked first: tasks must not overlap). What HomePower
itself sends to a battery does not depend on any of this."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Coroutine
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .core import anker_app as plans
from .core import ecoflow_app as app
from .core.serde import ValidationError
from .drivers.ecoflow_app_cloud import EcoFlowAppCloud

_LOGGER = logging.getLogger(__name__)
TICK_S = 30


def _client(hass: HomeAssistant, conf: dict[str, Any], on_auth: Callable[[dict[str, Any]], None]) -> EcoFlowAppCloud:
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    return EcoFlowAppCloud(async_get_clientsession(hass), str(conf["username"]), str(conf["password"]),
                           auth=conf["auth"] if isinstance(conf.get("auth"), dict) else None, on_auth=on_auth)


class EcoFlowAppSchedules:
    """Reads the account's schedules now and then, and when asked; changes a task when asked."""

    def __init__(self, hass: HomeAssistant, conf: dict[str, Any]) -> None:
        self.hass, self.conf = hass, conf
        self.client = _client(hass, conf, self._keep_auth)
        last = conf["last"] if isinstance(conf.get("last"), dict) else {}
        self.batteries: list[app.Battery] = app.unpack(last.get("batteries"))      # shown until read again
        self.read_at: datetime | None = dt_util.parse_datetime(str(last.get("at"))) if self.batteries else None
        self.changed: Callable[[], None] | None = None
        self.keep: Callable[[], Coroutine[Any, Any, None]] | None = None
        self.error = ""
        self.auth_failed = False
        self._unsub: Callable[[], None] | None = None
        self._stopped = False
        self._tried = False
        self._lock = asyncio.Lock()
        self._next = self._read = -1e18

    def _keep_auth(self, auth: dict[str, Any]) -> None:
        self.conf["auth"] = dict(auth)
        self._save()

    def _save(self) -> None:
        if self.keep is not None and not self._stopped:
            self.hass.async_create_task(self.keep())

    def _kept(self) -> None:
        self.read_at = dt_util.utcnow()
        self.conf["last"] = {"at": self.read_at.isoformat(), "batteries": app.pack(self.batteries)}
        self._save()

    def start(self) -> None:
        from homeassistant.helpers.event import async_track_time_interval

        self._unsub = async_track_time_interval(self.hass, self._tick, timedelta(seconds=TICK_S))
        self._tick()

    def stop(self) -> None:
        self._stopped = True
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    @callback
    def _tick(self, _now: Any = None) -> None:
        if not (self._stopped or self.auth_failed or self._lock.locked() or time.monotonic() < self._next):
            self.hass.async_create_background_task(self.poll(), "homepower ecoflow app schedules")

    def _failed(self, err: app.EcoFlowAppError) -> None:
        self.auth_failed = isinstance(err, app.EcoFlowAuthError)     # (not tried again with a login refused)
        if self.error != str(err):
            _LOGGER.log(logging.WARNING if self.auth_failed else logging.INFO, "EcoFlow app schedules: %s", err)
        first, self._tried = not self._tried, True
        self.error, self._next = str(err), time.monotonic() + (app.FIRST_RETRY_S if first else app.RETRY_S)

    async def poll(self) -> None:
        """Read the schedules. After a failure the ones read before stay shown, with what went wrong."""
        async with self._lock:
            if self.auth_failed or time.monotonic() - self._read < app.REFRESH_MIN_S:
                return
            try:
                found = await self.client.read()
                old = {b.sn: b for b in self.batteries}
                heard, silent, known = any(b.tasks is not None for b in found), 0, False
                for b in found:                        # a battery that did not answer this time: what it said before
                    had = old.get(b.sn)
                    if had is not None:
                        b.family = b.family or had.family
                        if b.scheduled is None:
                            b.scheduled, b.mode = had.scheduled, had.mode
                    if b.tasks is None:
                        b.tasks = had.tasks if had is not None else None
                        if b.online and b.family:
                            silent, known = silent + 1, known or b.tasks is not None
                self.batteries, self._read = found, time.monotonic()
                if heard or not silent:
                    self._kept()
                if silent:                             # said; and tried again soon, unless it has never given one
                    first = not self._tried
                    self._failed(app.EcoFlowAppError("the battery did not send its schedule" if len(found) == 1 else f"{silent} of {len(found)} batteries did not send a schedule"))
                    if not (first or known):
                        self._next = self._read + app.POLL_S
                else:
                    self._tried, self.error, self._next = True, "", self._read + app.POLL_S
            except app.EcoFlowAppError as err:
                self._failed(err)
        self._tell()

    def _tell(self) -> None:
        if self.changed is not None and not self._stopped:
            self.changed()

    async def write(self, sn: str, index: int, raw: dict[str, Any]) -> None:
        """Change one task (ValidationError, in words, when it cannot be or the battery did not show it)."""
        async with self._lock:
            bat = next((b for b in self.batteries if b.sn == sn), None)
            if bat is None:
                raise ValidationError("that battery is no longer in the EcoFlow account: press Refresh EcoFlow")
            if self.auth_failed:                       # (not tried again with a login refused)
                raise ValidationError(self.error)
            try:
                await self.client.write(bat, index, raw)
            except ValueError as err:
                self._tell()                           # (it may have been changed in the app: shown as it is now)
                raise ValidationError(str(err)) from err
            except app.EcoFlowAppError as err:
                self.error, self.auth_failed = str(err), isinstance(err, app.EcoFlowAuthError)
                self._tell()
                raise ValidationError(str(err)) from err
            self.error = ""
            self._kept()
        self._tell()


class EcoFlowAppMixin:
    if TYPE_CHECKING:
        hass: HomeAssistant
        devices: dict[str, dict[str, Any]]
        ihd_conf: dict[str, Any]
        ecoflow_app: EcoFlowAppSchedules | None

        async def _save(self) -> None: ...

        def start_ihd(self, only: str | None = None) -> None: ...

    def _ecoflow_app_conf(self) -> dict[str, Any] | None:
        got = self.ihd_conf.get("ecoflow_app")
        return got if isinstance(got, dict) and all(got.get(k) and isinstance(got[k], str) for k in ("username", "password")) else None

    def ecoflow_app_view(self) -> dict[str, Any] | None:
        """For the Schedules and Plan tabs; None in a home with no EcoFlow battery and no EcoFlow app login."""
        conf, running = self._ecoflow_app_conf(), self.ecoflow_app
        if conf is None and not any(app.is_ecoflow(d) for d in self.devices.values()):
            return None
        out: dict[str, Any] = {"login": conf is not None, "username": conf["username"] if conf else "", "error": "", "auth_failed": False,
                               "read_at": None, "batteries": {}, "others": []}
        if running is None:
            return out
        out.update(error=running.error, auth_failed=running.auth_failed, read_at=running.read_at.isoformat() if running.read_at else None)
        now, where = dt_util.now(), app.match(self.devices.values(), running.batteries)
        views: list[dict[str, Any] | None] = []
        for n, b in enumerate(running.batteries):
            plan = b.plan(now.date())
            views.append(None if b.tasks is None else {
                "key": f"#{n}", "device_name": b.name, "family": b.family, "online": b.online, "scheduled": b.scheduled, "mode": b.mode, "custom": plan.custom,
                "tasks": sorted((t.view() for t in b.tasks), key=lambda t: (t["start"], t["index"])), "clashes": app.clashes(b.tasks, now.date()),
                "week": plans.week_view(plan), "segments": plans.segments(plan, now, 24, dt_util.DEFAULT_TIME_ZONE)})
        out["batteries"] = {did: {**v, "key": did} for did, n in where.items() if (v := views[n]) is not None}
        out["others"] = [v for n, v in enumerate(views) if v is not None and v["tasks"] and n not in where.values()]
        return out

    async def save_ecoflow_app(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        """Keep the EcoFlow app's login, once it has been accepted. An empty password keeps the one kept."""
        username, password = str(raw.get("username") or "").strip(), str(raw.get("password") or "")
        old = self._ecoflow_app_conf()
        if not password and old is not None and old["username"] == username:
            password = old["password"]
        if not username or not password:
            raise ValidationError("enter the email address and password you use in the EcoFlow app")
        conf: dict[str, Any] = {"username": username, "password": password}
        if old is not None and old["username"] == username and "last" in old:
            conf["last"] = old["last"]                    # (what was read before stays shown until it is read again)
        try:
            found = await _client(self.hass, conf, lambda auth: conf.update(auth=dict(auth))).batteries()
        except app.EcoFlowAppError as err:
            raise ValidationError(str(err)) from err
        if not found:
            raise ValidationError("that login works, but its account has no device: check it is the account your batteries are in")
        self.ihd_conf["ecoflow_app"] = conf
        await self._save()
        self.start_ihd("ecoflow_app")
        return await self.refresh_ecoflow_app()

    def _ecoflow_reader(self) -> EcoFlowAppSchedules:
        if self.ecoflow_app is None:
            raise ValidationError("no EcoFlow app login is kept")
        return self.ecoflow_app

    async def refresh_ecoflow_app(self) -> dict[str, Any] | None:
        await self._ecoflow_reader().poll()
        return self.ecoflow_app_view()

    async def set_ecoflow_task(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        """Change one of a battery's tasks, as set on the Schedules tab: key (its battery), index, enabled, start, end, soc, limit_w."""
        reader, key = self._ecoflow_reader(), str(raw.get("key") or "")
        where = app.match(self.devices.values(), reader.batteries)
        n = where.get(key)
        if n is None and key.startswith("#") and key[1:].isdigit() and int(key[1:]) not in where.values():
            n = int(key[1:])
        if n is None or n >= len(reader.batteries):
            raise ValidationError("that battery is not in the EcoFlow account: press Refresh EcoFlow")
        await reader.write(reader.batteries[n].sn, int(raw.get("index") or 0), raw)
        return self.ecoflow_app_view()

    async def remove_ecoflow_app(self) -> dict[str, Any] | None:
        if self._ecoflow_app_conf() is None:
            raise ValidationError("no EcoFlow app login is kept")
        self.ihd_conf.pop("ecoflow_app", None)
        await self._save()
        self.start_ihd("ecoflow_app")
        return self.ecoflow_app_view()
