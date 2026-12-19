"""The EcoFlow app's schedules on the Plan screen (#558) in real Home Assistant, against a fake EcoFlow client: nothing
offered without an EcoFlow battery, the login refused and accepted, the live view the panel gets, Refresh, the half-hourly
read and its failures, a login refused later (not tried again), a task changed (refused when it would overlap, confirmed
or not by the battery), the token kept, a restart showing what was read before, diagnostics without the account or the
batteries' names, and removal."""
import _home  # noqa: F401 - sets up the paths first
import asyncio, json, time
from types import SimpleNamespace
from custom_components.homepower import diagnostics, manager_ecoflow_app as M, websocket_api as H
from custom_components.homepower.core import ecoflow_app as app
from custom_components.homepower.drivers import ecoflow_app_cloud as C
from custom_components.homepower.manager import HomePowerManager

E = app.encode
SN_ES, SN_X = "ES00000000000001", "ES00000000000002"


def row(index, a, b, on=1, charge=True, limit=1000):
    fs = [(2, 0, index)] + ([(3, 0, 1)] if on else []) + [(5, 0, 1), (7, 2, app.varint(b << 16 | a))]
    if charge:
        fs.append((8, 2, E([(1, 0, 1), (3, 2, E([(1, 2, SN_ES.encode()), (2, 0, 100), (3, 0, limit)]))])))
    else:
        fs.append((9, 2, E([(1, 0, 0)])))
    return E(fs)


ROWS = [row(1, 60, 450), row(2, 450, 960, charge=False), row(3, 1080, 1260, on=0)]
STATE = {"password": "right", "fail": None, "write_fail": None, "devices": [SN_ES, SN_X], "rows": ROWS, "mode": 2}
ASKED = []


def bat(sn):
    b = app.Battery(sn, "STREAM 5000" if sn == SN_ES else "Cabin battery")
    report = app.Message(254, 39, False, E([(25, 0, STATE["mode"]), (40, 2, b"".join(app.one(1, r) for r in STATE["rows"]))]))
    app.read_report(b, report)
    return b


async def f_login(self):
    ASKED.append("login")
    if self.password != STATE["password"]:
        raise app.EcoFlowAuthError("EcoFlow did not accept the login (wrong password)")
    self.auth = {"token": f"tok{len(ASKED)}", "user_id": "42"}
    if self.on_auth:
        self.on_auth(self.auth)


async def f_batteries(self):
    ASKED.append("devices")
    if STATE["fail"] is not None:
        raise STATE["fail"]
    if not self.auth.get("token"):
        await self.login()
    return [app.Battery(sn, "x") for sn in STATE["devices"]]


async def f_read(self):
    await self.batteries()
    ASKED.append("read")
    return [bat(sn) if sn != SN_X or STATE.get("x_answers", True) else app.Battery(sn, "Cabin battery") for sn in STATE["devices"]]


async def f_write(self, b, index, raw):
    new, _, _ = app.change(b, index, raw)
    ASKED.append(("write", index))
    if STATE["write_fail"] is not None:
        raise STATE["write_fail"]
    b.tasks = [new if t.index == index else t for t in b.tasks]
    return new


C.EcoFlowAppCloud.login, C.EcoFlowAppCloud.batteries, C.EcoFlowAppCloud.read, C.EcoFlowAppCloud.write = f_login, f_batteries, f_read, f_write


async def main():
    from homeassistant.helpers import aiohttp_client
    aiohttp_client.async_get_clientsession = lambda hass: SimpleNamespace()
    h = await _home.Home().start(batteries=())
    hass, entry, mgr, coord = h.hass, h.entry, h.mgr, h.coord
    entry.runtime_data.coordinator = coord
    hass.data.setdefault("websocket_api", {})
    H.async_register(hass)
    cmds, out = hass.data["websocket_api"], {}

    class Conn:
        user = SimpleNamespace(is_admin=True)
        def send_result(self, i, result=None): out["r"] = ("ok", json.loads(json.dumps(result)))
        def send_error(self, i, code, msg): out["r"] = ("err", code, msg)
        def async_handle_exception(self, msg, err): out["r"] = ("exc", repr(err))
    conn = Conn()

    async def call(type_, **kw):
        handler, schema = cmds[type_]
        out.pop("r", None)
        msg = {"id": 1, "type": type_, **kw}
        handler(hass, conn, msg if schema is False else schema(msg))
        for _ in range(500):
            if "r" in out:
                break
            await asyncio.sleep(0.02)
        return out.get("r")

    async def ticked(reader):
        reader._tick()
        for _ in range(200):
            await asyncio.sleep(0.01)
            if not reader._lock.locked():
                break

    # ---- no EcoFlow battery: nothing offered. One, and no login: the offer
    assert mgr.ecoflow_app is None and coord.view()["ecoflow_app"] is None
    mgr.devices["es"] = {"device_id": "es", "name": "ES5000", "kind": "ecoflow_stream_ac_5000", "driver": "ecoflow_stream",
                         "connection": {"sn": SN_ES, "access_key": "k", "secret_key": "s"}}
    v = coord.view()["ecoflow_app"]
    assert v["login"] is False and v["batteries"] == {} and not ASKED
    for t in ("refresh", "remove"):
        assert "no EcoFlow app login" in (await call(f"homepower/ecoflow_app/{t}"))[2]
    assert "no EcoFlow app login" in (await call("homepower/ecoflow_app/task", key="es", index=1, enabled=True, start="01:00", end="07:30"))[2]

    # ---- refused: nothing typed, a wrong password, an account with no device
    assert "enter the email address" in (await call("homepower/ecoflow_app/save", username=" ", password="x"))[2]
    assert "did not accept" in (await call("homepower/ecoflow_app/save", username="me@example.com", password="wrong"))[2]
    STATE["devices"] = []
    assert "no device" in (await call("homepower/ecoflow_app/save", username="me@example.com", password="right"))[2]
    STATE["devices"] = [SN_ES, SN_X]
    assert mgr.ecoflow_app is None and "ecoflow_app" not in mgr.ihd_conf
    print("refused  : nothing typed, a wrong password, an empty account; nothing kept")

    # ---- saved: read at once; the ES5000 matched by its serial, the other listed by its name
    ASKED.clear()
    r = await call("homepower/ecoflow_app/save", username=" me@example.com ", password="right")
    assert r[0] == "ok", r
    v = r[1]
    assert v["login"] and v["username"] == "me@example.com" and v["error"] == "" and v["read_at"] and ASKED.count("login") == 1
    b = v["batteries"]["es"]
    assert b["key"] == "es" and b["custom"] and b["family"] == "bkw" and [t["index"] for t in b["tasks"]] == [1, 2, 3]
    assert b["week"][0]["slots"][0] == {"start": "01:00", "end": "07:30", "mode": "charge", "power_w": 1000, "soc": 100} and b["segments"]
    assert [o["device_name"] for o in v["others"]] == ["Cabin battery"] and v["others"][0]["key"] == "#1"
    assert "right" not in json.dumps(coord.view()) and mgr.ihd_conf["ecoflow_app"]["auth"]["token"].startswith("tok")
    print("saved    : one login, the ES5000 matched, the other battery listed by its name")

    # ---- diagnostics: no account, password, token or battery name
    d = json.dumps(await diagnostics.async_get_config_entry_diagnostics(hass, entry), default=str)
    assert "ecoflow_app" in d and not any(x in d for x in ("me@example.com", "Cabin battery", "tok", SN_ES))

    # ---- a task changed: refused when it would overlap, or is not right; changed, and kept
    reader, told = mgr.ecoflow_app, []
    reader.changed = lambda: told.append(1)
    r = await call("homepower/ecoflow_app/task", key="es", index=3, enabled=True, start="07:00", end="08:00", soc=100, limit_w=1000)
    assert r[0] == "err" and "overlap task" in r[2] and not any(isinstance(a, tuple) for a in ASKED), r
    for soc, limit, why in ((150, 0, "1 to 100 %"), (0, 0, "1 to 100 %"), (90, -5, "0 to 20000 W"), (90, 30000, "0 to 20000 W")):     # (in words (#563))
        r = await call("homepower/ecoflow_app/task", key="es", index=1, enabled=True, start="00:30", end="07:30", soc=soc, limit_w=limit)
        assert r[0] == "err" and why in r[2] and "dictionary" not in r[2], r
    for key, index in (("nope", 1), ("#9", 1), ("#0", 1)):          # (#0 is the ES5000, which is matched: called by its id)
        assert "not in the EcoFlow account" in (await call("homepower/ecoflow_app/task", key=key, index=index, enabled=True, start="01:00", end="07:30"))[2]
    r = await call("homepower/ecoflow_app/task", key="es", index=1, enabled=True, start="00:30", end="07:30", soc=90, limit_w=950)
    assert r[0] == "ok" and r[1]["batteries"]["es"]["tasks"][0] == {
        "index": 1, "enabled": True, "running": False, "kind": "charge", "days": list(range(7)), "once": None, "start": "00:30", "end": "07:30",
        "soc": 90, "limit_w": 950, "home_w": 0} and told, r
    await hass.async_block_till_done()
    assert len((await mgr._store.async_load())["ihd"]["ecoflow_app"]["last"]["batteries"]) == 2
    assert (await call("homepower/ecoflow_app/task", key="#1", index=3, enabled=True, start="18:00", end="21:00", soc=100, limit_w=0))[0] == "ok"
    # the battery did not show it: said (and on the Plan screen), the read kept
    STATE["write_fail"] = app.EcoFlowAppError("the battery did not show the change within two minutes")
    r = await call("homepower/ecoflow_app/task", key="es", index=1, enabled=False, start="00:30", end="07:30", soc=90, limit_w=950)
    assert "did not show" in r[2] and "did not show" in mgr.ecoflow_app_view()["error"]
    # the login refused while changing one: not tried again by the next timed read either
    STATE["write_fail"] = app.EcoFlowAuthError("EcoFlow did not accept the login (changed)")
    assert "did not accept" in (await call("homepower/ecoflow_app/task", key="es", index=1, enabled=False, start="00:30", end="07:30", soc=90, limit_w=950))[2]
    assert mgr.ecoflow_app_view()["auth_failed"]
    reader.auth_failed, STATE["write_fail"] = False, None
    print("change   : an overlap refused; a change kept; one not shown by the battery said")

    # ---- the battery gone from the account meanwhile
    from custom_components.homepower.core.serde import ValidationError
    try:
        await reader.write("GONE", 1, {})
        raise AssertionError("written")
    except ValidationError as err:
        assert "no longer in the EcoFlow account" in str(err)

    # ---- Refresh: read again, but not twice in ten seconds; the timer waits half an hour
    n = len(ASKED)
    await call("homepower/ecoflow_app/refresh")
    await ticked(reader)
    assert len(ASKED) == n
    STATE["mode"], reader._read = 1, -1e18
    v = (await call("homepower/ecoflow_app/refresh"))[1]
    assert v["batteries"]["es"]["scheduled"] is False and not v["batteries"]["es"]["segments"] and not v["batteries"]["es"]["custom"]
    assert time.monotonic() + app.POLL_S - 60 < reader._next <= time.monotonic() + app.POLL_S
    # a battery that does not answer this time: what it said before is kept
    STATE["mode"], STATE["x_answers"], reader._next, reader._read = 2, False, 0, -1e18
    await ticked(reader)
    v = mgr.ecoflow_app_view()
    assert v["batteries"]["es"]["custom"] and v["others"][0]["tasks"]
    assert v["batteries"]["es"]["clashes"] == [] and v["others"][0]["clashes"] == []          # (none overlap: #638)
    assert v["error"] == "1 of 2 batteries did not send a schedule" and reader._next <= time.monotonic() + app.RETRY_S, "said, and tried again soon"
    # one that has never given a schedule: said, but not asked for it every few minutes; none answered: the last read's time stays
    reader.batteries, reader._read, read_at, real_bat = [], -1e18, reader.read_at, globals()["bat"]
    STATE["x_answers"] = True
    globals()["bat"] = lambda sn: app.Battery(sn, "x", "bkw")
    await reader.poll()
    assert "2 of 2" in reader.error and reader.read_at == read_at and reader._next > time.monotonic() + app.RETRY_S
    globals()["bat"] = real_bat
    reader._read = -1e18
    await reader.poll()
    assert reader.error == ""
    real_read = reader.client.read                                     # an account of one battery that did not answer

    async def one_silent():
        return [app.Battery("solo", "x", "bkw")]
    reader.client.read, reader._read = one_silent, -1e18
    await reader.poll()
    assert reader.error == "the battery did not send its schedule", reader.error
    reader.client.read, reader._read = real_read, -1e18
    await reader.poll()
    assert reader.error == ""
    print("refresh  : reads again; a battery that did not answer keeps what it said before")

    # ---- a failure: said, the schedules read before kept, tried again in five minutes
    for _ in range(2):
        STATE["fail"], reader._read = app.EcoFlowAppError("no answer from EcoFlow"), -1e18
        v = (await call("homepower/ecoflow_app/refresh"))[1]
    assert v["error"] == "no answer from EcoFlow" and v["batteries"]["es"]["custom"] and not v["auth_failed"]
    assert time.monotonic() + app.FIRST_RETRY_S < reader._next <= time.monotonic() + app.RETRY_S
    STATE["fail"], reader._read = None, -1e18
    assert (await call("homepower/ecoflow_app/refresh"))[1]["error"] == ""

    # ---- the login refused later: said, and never tried again by itself
    STATE["password"], reader.client.auth, reader._read, reader._next = "new", {}, -1e18, 0
    await ticked(reader)
    v, n = mgr.ecoflow_app_view(), len(ASKED)
    assert "did not accept" in (await call("homepower/ecoflow_app/task", key="es", index=1, enabled=True, start="00:30", end="07:30", soc=90, limit_w=950))[2]
    assert v["auth_failed"] and "did not accept" in v["error"]
    await ticked(reader)
    await call("homepower/ecoflow_app/refresh")
    assert len(ASKED) == n
    assert "did not accept" in (await call("homepower/ecoflow_app/save", username="me@example.com"))[2]       # (the one kept)
    assert (await call("homepower/ecoflow_app/save", username="me@example.com", password="new"))[0] == "ok"
    assert reader._stopped and mgr.ecoflow_app is not reader and not mgr.ecoflow_app.auth_failed
    reader.stop()
    print("failures : an outage keeps what was read; a refused login is asked for, not retried")

    # ---- the token renewed while running is saved
    mgr.ecoflow_app.client.auth, mgr.ecoflow_app._read = {}, -1e18
    await call("homepower/ecoflow_app/refresh")
    await hass.async_block_till_done()
    assert (await mgr._store.async_load())["ihd"]["ecoflow_app"]["auth"]["token"] == mgr.ecoflow_app.client.auth["token"]

    # ---- a restart: what was read before shown at once, read again with the token kept
    again = HomePowerManager(hass)
    await again.async_load()
    assert again.ecoflow_app_view()["login"] and again.ecoflow_app_view()["read_at"] is None
    STATE["fail"] = app.EcoFlowAppError("could not reach EcoFlow")
    again.start_ihd("ecoflow_app")
    v = again.ecoflow_app_view()
    assert v["batteries"]["es"]["tasks"] and v["read_at"], "shown before anything is read"
    await asyncio.sleep(0.1)
    assert again.ecoflow_app_view()["error"] and app.FIRST_RETRY_S - 10 < again.ecoflow_app._next - time.monotonic() <= app.FIRST_RETRY_S
    STATE["fail"] = None
    ASKED.clear()
    again.ecoflow_app._next = 0
    await ticked(again.ecoflow_app)
    assert again.ecoflow_app_view()["error"] == "" and "login" not in ASKED and "read" in ASKED
    again.stop_ihd("ecoflow_app")
    again.ecoflow_app = None
    print("restart  : the last read shown at once, read again with the token kept")

    # ---- settings damaged on disk: no token
    assert M._client(hass, {"username": "u", "password": "p", "auth": "x"}, lambda a: None).auth == {}

    # ---- removed
    v = (await call("homepower/ecoflow_app/remove"))[1]
    assert v["login"] is False and mgr.ecoflow_app is None and "ecoflow_app" not in mgr.ihd_conf
    mgr.devices.pop("es")
    assert mgr.ecoflow_app_view() is None
    print("removed  : the login is gone; with no EcoFlow battery nothing is offered")
    print("ALL OK")


asyncio.run(main())
