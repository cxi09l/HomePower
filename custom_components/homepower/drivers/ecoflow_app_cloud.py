"""EcoFlow with the EcoFlow app's login: reads and changes the schedules set in the app (core/ecoflow_app.py has the
formats) (#558).

The login (email and password, the password sent base64 as the app sends it, over HTTPS) gives a token, kept so a restart
does not log in again, and the account's MQTT login. Each read or change is one short MQTT connection, as the app's own
client: the batteries are asked for their full report (or sent the change), and their answers waited for."""
from __future__ import annotations

import asyncio
import base64
import random
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date
from typing import Any, Protocol

import aiohttp

from ..core import ecoflow_app as app
from .stamp import stamp

TIMEOUT_S = 20


class Link(Protocol):
    async def subscribe(self, topics: list[str]) -> None: ...

    async def publish(self, topic: str, payload: bytes) -> None: ...

    async def recv(self, timeout: float) -> tuple[str, bytes] | None: ...


class _AioLink:
    """aiomqtt's client: what arrives is queued by a task of its own, so waiting for it can time out safely."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.queue: asyncio.Queue[tuple[str, bytes] | None] = asyncio.Queue()       # (None: the connection is gone)
        self.task = asyncio.get_running_loop().create_task(self._pump())

    async def _pump(self) -> None:
        try:
            async for msg in self.client.messages:
                self.queue.put_nowait((str(msg.topic), bytes(msg.payload)))
        except Exception:  # noqa: BLE001 - dropped: recv() says so, rather than waiting for answers that cannot come
            pass
        self.queue.put_nowait(None)

    async def subscribe(self, topics: list[str]) -> None:
        await self.client.subscribe([(t, 1) for t in topics])

    async def publish(self, topic: str, payload: bytes) -> None:
        await self.client.publish(topic, payload, qos=1)

    async def recv(self, timeout: float) -> tuple[str, bytes] | None:
        try:
            got = await asyncio.wait_for(self.queue.get(), max(0.0, timeout))
        except asyncio.TimeoutError:
            return None
        if got is None:
            raise ConnectionError("the connection dropped")
        return got


@asynccontextmanager
async def mqtt_link(cert: dict[str, Any], client_id: str) -> AsyncIterator[Link]:
    import ssl

    import aiomqtt

    tls = await asyncio.get_running_loop().run_in_executor(None, ssl.create_default_context)    # (reads files: off the loop)
    async with aiomqtt.Client(str(cert["url"]), int(cert.get("port") or 8883), username=str(cert["certificateAccount"]),
                              password=str(cert["certificatePassword"]), tls_context=tls, identifier=client_id, keepalive=60) as client:
        link = _AioLink(client)
        try:
            yield link
        finally:
            link.task.cancel()


class EcoFlowAppCloud:
    def __init__(self, session: aiohttp.ClientSession, email: str, password: str, *, auth: dict[str, Any] | None = None,
                 on_auth: Callable[[dict[str, Any]], None] | None = None, connect: Callable[..., Any] = mqtt_link) -> None:
        self.session, self.email, self.password = session, email, password
        self.auth, self.on_auth, self.connect = dict(auth or {}), on_auth, connect

    async def _http(self, method: str, path: str, *, body: dict[str, Any] | None = None, params: dict[str, Any] | None = None) -> dict[str, Any]:
        headers = {"lang": "en_US", "content-type": "application/json"}
        if self.auth.get("token"):
            headers["Authorization"] = f"Bearer {self.auth['token']}"
        try:
            async with self.session.request(method, app.HOST + path, json=body, params=params, headers=headers,
                                            timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as resp:
                status = resp.status
                try:
                    data = await resp.json(content_type=None)
                except ValueError:
                    data = None
        except asyncio.TimeoutError as err:
            raise app.EcoFlowAppError("no answer from EcoFlow") from err
        except aiohttp.ClientError as err:
            raise app.EcoFlowAppError(f"could not reach EcoFlow ({type(err).__name__})") from err
        answer = data if isinstance(data, dict) else {}
        if status == 429:
            raise app.EcoFlowAppError("EcoFlow asked HomePower to slow down (too many requests)")
        if status >= 500:
            raise app.EcoFlowAppError(f"EcoFlow is not working just now ({status})")
        if status >= 400 and "code" not in answer:
            return {"code": status, "message": "refused"}
        if "code" not in answer:               # a web page, say (maintenance, a Wi-Fi sign-in): not a login refused, so tried again
            raise app.EcoFlowAppError("what answered was not EcoFlow's service")
        return answer

    async def login(self) -> None:
        self.auth = {}
        got = await self._http("POST", app.LOGIN, body={"email": self.email, "password": base64.b64encode(self.password.encode()).decode(),
                                                        "scene": "IOT_APP", "userType": "ECOFLOW"})
        data = got["data"] if isinstance(got.get("data"), dict) else {}
        token, user = data.get("token"), data["user"].get("userId") if isinstance(data.get("user"), dict) else None
        if str(got.get("code")) != "0" or not token or not user:
            why = str(got.get("message") or got.get("code") or "no answer").replace(self.email, "<email>")[:80]
            raise app.EcoFlowAuthError(f"EcoFlow did not accept the login ({why})")
        self.auth = {"token": str(token), "user_id": str(user)}
        if self.on_auth is not None:
            self.on_auth(self.auth)

    async def ask(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """A request with the token: logged in first when there is none, and once more when the one kept is refused."""
        fresh = not self.auth.get("token")
        if fresh:
            await self.login()
        got = await self._http("GET", path, params=params)
        if str(got.get("code")) != "0" and not fresh:
            await self.login()
            got = await self._http("GET", path, params=params)
        if str(got.get("code")) != "0":
            raise app.EcoFlowAppError(f"EcoFlow answered {got.get('code')}: {str(got.get('message') or '')[:80]}")
        return got.get("data")

    async def batteries(self) -> list[app.Battery]:
        """The account's devices, as batteries whose schedules are still to be read."""
        out = []
        for d in (got if isinstance(got := await self.ask(app.DEVICES), list) else []):
            if isinstance(d, dict) and (sn := str(d.get("sn") or "")):
                try:
                    fam = app.FAMILIES.get(int(d.get("productType") or 0), "")
                except (TypeError, ValueError):
                    fam = ""
                out.append(app.Battery(sn, str(d.get("deviceName") or "")[:60], fam, online=str(d.get("online")) == "1"))
        return out

    # ---------------------------------------------------------------- over MQTT

    def _topics(self, sn: str) -> tuple[str, str, str]:
        """(its reports, where commands go, where its answers come)."""
        base = f"/app/{self.auth['user_id']}/{sn}/thing/property"
        return f"/app/device/property/{sn}", f"{base}/set", f"{base}/set_reply"

    @asynccontextmanager
    async def _session(self, sns: list[str]) -> AsyncIterator[Link]:
        if not self.auth.get("token") or not self.auth.get("user_id"):          # (logged in first: the request needs the user id)
            await self.login()
        cert = await self.ask(app.CERT, {"userId": self.auth.get("user_id", "")})
        if not isinstance(cert, dict) or not cert.get("url") or not cert.get("certificateAccount"):
            raise app.EcoFlowAppError("EcoFlow gave no MQTT login for the app")
        try:
            async with self.connect(cert, f"ANDROID_{str(uuid.uuid4()).upper()}_{self.auth['user_id']}") as link:
                await link.subscribe([t for sn in sns for t in (self._topics(sn)[0], self._topics(sn)[2])])
                yield link
        except app.EcoFlowAppError:
            raise
        except Exception as err:  # noqa: BLE001 - refused, dropped, aiomqtt missing...: said in words
            raise app.EcoFlowAppError(f"could not reach the batteries through EcoFlow ({type(err).__name__})") from err

    async def _send(self, link: Link, bat: app.Battery, pdata: bytes, cmd_id: int) -> None:
        await link.publish(self._topics(bat.sn)[1], app.envelope(pdata, bat.sn, cmd_id, random.randint(100000, 2**31 - 1)))

    async def _ask_report(self, link: Link, bat: app.Battery) -> None:
        if bat.family == "bkw":
            await self._send(link, bat, app.ASK_BKW, app.BKW_ASK)
        elif bat.family == "stream":
            await self._send(link, bat, app.ASK_STREAM, app.STREAM_WRITE)

    async def _wait(self, link: Link, found: list[app.Battery], done: Callable[[], bool], seconds: float,
                    on_msg: Callable[[app.Battery, app.Message], None] | None = None) -> None:
        """Take in what the batteries send until done() or the time is up, asking them again now and then (however much
        else arrives meanwhile)."""
        by_sn = {b.sn: b for b in found}
        asked = time.monotonic()
        end = asked + seconds
        while not done() and (left := end - time.monotonic()) > 0:
            if time.monotonic() - asked >= app.ASK_AGAIN_S:
                asked = time.monotonic()
                for b in found:
                    if b.online:
                        await self._ask_report(link, b)
            got = await link.recv(min(left, max(0.0, asked + app.ASK_AGAIN_S - time.monotonic())))
            if got is None:
                continue
            topic, payload = got
            parts = topic.strip("/").split("/")
            bat = by_sn.get(parts[2] if len(parts) > 4 else parts[-1])     # (/app/<user>/<sn>/... or /app/device/property/<sn>)
            if bat is None:
                continue
            for msg in app.messages(payload):
                app.read_report(bat, msg)
                if on_msg is not None:
                    on_msg(bat, msg)

    async def read(self) -> list[app.Battery]:
        """Every battery's schedule, as it reports it now."""
        found = await self.batteries()
        if not found:
            return found
        async with self._session([b.sn for b in found]) as link:
            for b in found:
                if b.online:
                    await self._ask_report(link, b)
            asked = [b for b in found if b.online and b.family]
            await self._wait(link, found, lambda: all(b.tasks is not None and b.scheduled is not None for b in asked), app.READ_WAIT_S)
        return found

    async def write(self, bat: app.Battery, index: int, raw: dict[str, Any]) -> app.Task:
        """Change one task, and wait for the battery to show it (ValueError: it cannot be; EcoFlowAppError: not shown).
        The battery is asked for its tasks first: what was read before may be half an hour old, and an ES5000 is sent its
        whole list, so a change made in the app since then would be undone."""
        today = date.fromisoformat(stamp()[:10])
        new, _, _ = app.change(bat, index, raw, today)           # (one that cannot be is refused without connecting)
        was = bat.tasks or []
        problem: ValueError | None = None
        refused: list[str] = []

        def heard(b: app.Battery, msg: app.Message) -> None:
            try:
                listed = app.acked(msg)
            except ValueError as err:
                refused.append(str(err))
                return
            if listed:
                b.tasks = listed

        def shown() -> bool:
            return bool(refused) or any(t.index == index and app.same(t, new) for t in bat.tasks or [])

        async with self._session([bat.sn]) as link:
            await self._ask_report(link, bat)
            await self._wait(link, [bat], lambda: bat.tasks is not was, app.READ_WAIT_S)
            if bat.tasks is was and bat.family == "bkw":
                raise app.EcoFlowAppError("the battery did not send its tasks, so nothing was changed: try again in a minute")
            try:
                seen, now = (next((t for t in ts if t.index == index), None) for ts in (was, bat.tasks or []))
                if seen and now and not app.same(seen, now):
                    raise ValueError("this task was changed in the EcoFlow app meanwhile, so nothing was sent: close this and look at it again")
                new, pdata, cmd_id = app.change(bat, index, raw, today)
            except ValueError as err:
                problem = err
            else:
                await self._send(link, bat, pdata, cmd_id)
                if bat.family == "stream":
                    await asyncio.sleep(2)
                    await self._ask_report(link, bat)
                await self._wait(link, [bat], shown, app.CONFIRM_WAIT_S, heard)
        if problem is not None:
            raise problem
        if refused:
            raise app.EcoFlowAppError(refused[0])
        if not shown():
            raise app.EcoFlowAppError("the battery did not show the change within two minutes: press Refresh EcoFlow to see what it has")
        return new
