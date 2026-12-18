"""The schedules set in the Anker app, as Anker's cloud keeps them, HA-free (drivers/anker_cloud.py asks for them) (#554).

HomePower's own control of a battery does not go through here. A slot can be changed from the Schedules tab (#613). E5000 Pro:
set_ems_mode stores the week in the cloud, which passes it on to the battery. X1: device_command only stores it, so the battery
is first given it over Anker's MQTT (x1_request), as the app does, and its answer waited for.

An account has sites, each with its devices (model and serial) and one schedule for the site:
  Solarbank 4 E5000 Pro and its kind   power_service/v2/ems/get_ems_mode   {mode_type, custom_rate_plan_info}
  X1                                   charging_hes_svc/get_device_command {electricity_strategy: {mode, custom_rate_plan_info}}
custom_rate_plan_info.custom_data_list is a list of {week: [days, 0 = Sunday], ranges: [{charging_type, start_time, end_time,
power, soc}]}, its times on the home's clock."""
from __future__ import annotations

import base64
import copy
import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Any, Iterable

from .clock import local_at
from .found import norm_serial

POLL_S = 1800                # a change made in the app is picked up within this
FIRST_RETRY_S = 120          # after the first read of a start failed: Home Assistant or the network may still be starting (#557)
RETRY_S = 300                # after a failure
REFRESH_MIN_S = 10           # Refresh pressed again sooner than this: the schedules just read are shown
SERVERS = {"eu": "https://ankerpower-api-eu.anker.com", "com": "https://ankerpower-api.anker.com"}
# the countries whose accounts are on the other server; everywhere else is on the European one
COM_COUNTRIES = frozenset("DZ LB SY EG LY TN MA JO PS AR AU BR HK IN MX NG NZ RU ZA KR TW US CA".split())
SITES, EMS_MODE, X1_COMMAND = "power_service/v1/site/get_site_list", "power_service/v2/ems/get_ems_mode", "charging_hes_svc/get_device_command"
SET_EMS_MODE, SET_X1_COMMAND = "power_service/v2/ems/set_ems_mode", "charging_hes_svc/device_command"
MQTT_INFO = "app/devicemanage/get_user_mqtt_info"
EDIT_MODELS = frozenset({"AE103"})      # those whose save has been seen to reach the battery
SLOT_MAX_W = 6000                       # for a battery not in HomePower, whose own limit is not known
# peak_type of a period of the X1's rate plan (the app's RatePlanType + 1), and day_type (#615)
RATE_TYPES = {1: "super_off_peak", 2: "off_peak", 3: "mid_peak", 4: "peak"}
RATE_DAYS = {2: [0, 1, 2, 3, 4], 1: [5, 6]}

# charging_type of a slot, as HomePower's own modes
SLOT_MODES = {0: "discharge", 1: "charge", 2: "auto", 3: "hold"}
# the app's mode, by its number: the Solarbank's (EmsModeType; 8: time slot, or backup only), and the X1's (ControlModel; its time
# of use by the rates typed in is also 51, by a tariff fetched 52) (#616)
MODES = {1: "self", 3: "custom", 4: "backup", 5: "tou", 7: "smart", 8: "slots", 9: "storm", 10: "offgrid", 12: "normal"}
X1_MODES = {0: "self", 1: "tou", 2: "offgrid", 11: "bill", 16: "slots", 20: "smart", 21: "custom", 51: "tou", 52: "tou"}
MODEL_NAMES = {"AE103": "Solarbank 4 E5000 Pro", "A5101": "X1", "A5102": "X1", "A17E1": "Solarbank Max", "A17E2": "Solarbank Max AC"}


class AnkerError(Exception):
    """Anker's cloud could not be read; the message is shown to the user."""


class AnkerAuthError(AnkerError):
    """The login was refused: not tried again until it is entered again."""


class AnkerNoPlan(AnkerError):
    """Anker's cloud has no schedule to give for this site."""


@dataclass(frozen=True)
class Slot:
    start_min: int           # minutes from midnight
    end_min: int             # (1440 = the end of the day)
    mode: str                # one of HomePower's modes, or "idle": 0 W to the home (its backup port is still fed)
    power_w: int
    soc: int | None          # charge to this level

    def view(self) -> dict[str, Any]:
        return {"start": hhmm(self.start_min), "end": hhmm(self.end_min), "mode": self.mode, "power_w": self.power_w, "soc": self.soc}


@dataclass
class Plan:
    mode: str                                                            # MODES / X1_MODES, else "other"
    days: list[list[Slot]] = field(default_factory=lambda: [[] for _ in range(7)])       # Monday first

    @property
    def custom(self) -> bool:
        """The app's own schedule is what the battery follows."""
        return self.mode == "custom"


@dataclass
class Site:
    site_id: str
    name: str
    devices: list[tuple[str, str]]         # (model, serial)
    plan: Plan | None = None               # None: none could be read for it
    rate_plan: Any = None                  # the X1's utility_rate_plan, as it came

    @property
    def editable(self) -> bool:
        """A slot of its schedule can be changed from HomePower."""
        if self.plan is None or not self.plan.custom:
            return False
        if not self.x1:
            return any(m in EDIT_MODELS for m, _ in self.devices)
        # the X1: only the form of plan whose message is known, the same every day with charging and self-consumption
        day = self.plan.days[0]
        return bool(day) and all(d == day for d in self.plan.days) and all(s.mode == "auto" or (s.mode == "charge" and s.soc is not None) for s in day)

    @property
    def x1(self) -> bool:
        return any(m.startswith("A510") for m, _ in self.devices)

    @property
    def model(self) -> str:
        return next((MODEL_NAMES[m] for m, _ in self.devices if m in MODEL_NAMES), "")


def pack(found: list[Site]) -> list[dict[str, Any]]:
    """What was read, as it is saved: shown after a restart until it has been read again (#557)."""
    return [{"site_id": s.site_id, "name": s.name, "devices": [list(d) for d in s.devices], "rates": s.rate_plan,
             "plan": None if s.plan is None else {"mode": s.plan.mode, "days": [
                 [[x.start_min, x.end_min, x.mode, x.power_w, x.soc] for x in day] for day in s.plan.days]}} for s in found]


def unpack(raw: Any) -> list[Site]:
    """pack() read back; nothing when what was saved is damaged."""
    def slot(v: Any) -> Slot:
        a, b, mode, w, soc = v
        if not 0 <= int(a) < int(b) <= 1440:
            raise ValueError(v)
        return Slot(int(a), int(b), str(mode), int(w), None if soc is None else int(soc))

    def plan(v: Any) -> Plan | None:
        if v is None:
            return None
        days = [[slot(x) for x in day] for day in v["days"]]
        if len(days) != 7:
            raise ValueError("not a week")
        return Plan(str(v["mode"]), days)
    try:
        return [Site(str(s["site_id"]), str(s["name"]), [(str(m), str(sn)) for m, sn in s["devices"]], plan(s["plan"]), s.get("rates")) for s in raw]
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return []


def hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _minutes(value: Any) -> int | None:
    try:
        h, m = (int(x) for x in str(value).split(":")[:2])
    except ValueError:
        return None
    return h * 60 + m if 0 <= m < 60 and 0 <= h * 60 + m <= 1440 else None


def _int(value: Any) -> int | None:
    try:
        return None if isinstance(value, bool) else int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None


def _rows(value: Any) -> list[dict[str, Any]]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def sites(data: Any) -> list[Site]:
    """The account's sites from get_site_list's data."""
    out = []
    for s in _rows(_dict(data).get("site_list")):
        if sid := str(s.get("site_id") or ""):
            out.append(Site(sid, str(s.get("site_name") or "")[:60],
                            [(str(d.get("device_model") or ""), norm_serial(d.get("device_sn")) or "") for d in _rows(s.get("site_device_list"))]))
    return out


def _slot(r: dict[str, Any]) -> Slot | None:
    a, b, mode = _minutes(r.get("start_time")), _minutes(r.get("end_time")), SLOT_MODES.get(-1 if (k := _int(r.get("charging_type"))) is None else k)
    if a is None or b is None or b <= a or mode is None:
        return None
    power, soc = max(0, _int(r.get("power")) or 0), _int(r.get("soc"))
    if mode == "discharge" and not power:
        mode = "idle"                             # the E5000 Pro's rest of the day: told to discharge at 0 W
    return Slot(a, b, mode, power, soc if mode == "charge" and soc is not None and 0 < soc <= 100 else None)


def _days(info: Any) -> list[list[Slot]]:
    days: list[list[Slot]] = [[] for _ in range(7)]
    for row in _rows(_dict(info).get("custom_data_list")):
        slots = [s for r in _rows(row.get("ranges")) if (s := _slot(r)) is not None]
        week = row.get("week")
        for d in {_int(x) for x in week} if isinstance(week, list) else set():
            if d is not None and 0 <= d <= 6:
                days[(d - 1) % 7].extend(slots)           # (0 = Sunday)
    return [sorted(d, key=lambda s: s.start_min) for d in days]


def solarbank_plan(data: Any) -> Plan:
    d = _dict(data)
    return Plan(MODES.get(_int(d.get("mode_type")) or 0, "other"), _days(d.get("custom_rate_plan_info")))


def x1_plan(data: Any) -> Plan:
    s = _dict(_dict(data).get("electricity_strategy"))
    return Plan(X1_MODES.get(-1 if (m := _int(s.get("mode"))) is None else m, "other"), _days(s.get("custom_rate_plan_info")))


def _price(value: Any) -> float | None:
    try:
        got = None if value is None or isinstance(value, bool) else float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return got if got is not None and math.isfinite(got) else None


def _month(value: Any) -> int | None:
    m = _int(str(value)[5:7])
    return m if m is not None and 1 <= m <= 12 else None


def rates_view(raw: Any, month: int) -> list[dict[str, Any]]:
    """The X1's rate plan as set in the app: its seasons (first and last month, is it now?), each with its periods, days with
    the same ones together (#615)."""
    out: list[dict[str, Any]] = []
    for s in _rows(_dict(raw).get("peak_sessions")):
        a, b = _month(s.get("start_time")), _month(s.get("end_time"))
        if a is None or b is None:
            continue
        groups: list[dict[str, Any]] = []
        for kind, days in sorted(RATE_DAYS.items(), reverse=True):
            found = []
            for r in _rows(s.get("peak_valley_prices")):
                x, y, rate = _minutes(r.get("start_time_period")), _minutes(r.get("end_time_period")), RATE_TYPES.get(_int(r.get("peak_type")) or 0)
                if _int(r.get("day_type")) == kind and x is not None and y is not None and x < y and rate is not None:
                    found.append((x, {"start": hhmm(x), "end": hhmm(y), "rate": rate, "buy": _price(r.get("buy")), "sell": _price(r.get("sell"))}))
            periods = [p for _, p in sorted(found, key=lambda f: f[0])]
            if periods and groups and groups[0]["periods"] == periods:
                groups[0]["days"] = [*groups[0]["days"], *days]
            elif periods:
                groups.append({"days": list(days), "periods": periods})
        if groups:
            out.append({"name": str(s.get("name") or "")[:40], "from": a, "to": b, "groups": groups,
                        "now": a <= month <= b if a <= b else month >= a or month <= b})
    return out


def change_slot(info: Any, raw: dict[str, Any], max_w: int, min_w: int = 1, x1: bool = False) -> dict[str, Any]:
    """custom_rate_plan_info with one slot changed: the one that was raw["was"] (start, end, mode, power_w) on raw["days"] gets
    raw's start, end and power_w (and, on the X1, the level it charges to: soc). A slot that met it at a time now moved moves with it, so a day filled from end to end
    stays so. ValueError, in words, when it cannot be."""
    start, end = _minutes(raw.get("start")), _minutes(raw.get("end"))
    end = 1440 if end == 0 else end                                  # (00:00 as the end: the end of the day)
    if start is None or end is None:
        raise ValueError("enter a start and an end")
    if not x1 and (start % 30 or end % 30):
        raise ValueError("this battery takes times on the hour or half hour only")
    if end <= start:
        raise ValueError("the end must be after the start (a slot cannot run on past midnight: end it at 00:00)")
    was, days = raw["was"], {int(d) for d in raw["days"]}
    power = 0 if was["mode"] not in ("charge", "discharge") else _int(raw.get("power_w")) or 0
    if was["mode"] in ("charge", "discharge") and not min_w <= power <= max_w:
        raise ValueError(f"enter a power from {min_w} to {max_w} W")
    soc = _int(raw.get("soc")) if x1 and was["mode"] == "charge" else None
    if x1 and was["mode"] == "charge" and (soc is None or not 1 <= soc <= 100):
        raise ValueError("enter a level to charge to from 1 to 100 %")
    old = (_minutes(was["start"]), _minutes(was["end"]), was["mode"], was["power_w"])
    new, left = copy.deepcopy(_dict(info)), set(days)
    for row in _rows(new.get("custom_data_list")):
        week = row.get("week")
        on = {(d - 1) % 7 for x in (week if isinstance(week, list) else []) if (d := _int(x)) is not None}
        hit = next((r for r in _rows(row.get("ranges")) if (s := _slot(r)) is not None and (s.start_min, s.end_min, s.mode, s.power_w) == old), None)
        if hit is None or not on & days:
            continue
        if not on <= days:
            raise ValueError("the schedule was changed in the Anker app meanwhile: it is shown as it is now")
        left -= on
        for r in _rows(row.get("ranges")):
            if r is not hit and _minutes(r.get("end_time")) == old[0]:
                r["end_time"] = hhmm(start)
            elif r is not hit and _minutes(r.get("start_time")) == old[1]:
                r["start_time"] = hhmm(end)
        hit.update(start_time=hhmm(start), end_time=hhmm(end))
        if was["mode"] in ("charge", "discharge"):
            hit["power"] = power
        if soc is not None:
            hit["soc"] = soc
        times = sorted((a, b) for r in _rows(row.get("ranges")) if (a := _minutes(r.get("start_time"))) is not None and (b := _minutes(r.get("end_time"))) is not None)
        if any(b <= a for a, b in times) or any(y < b for (_, b), (y, _) in zip(times, times[1:])):
            raise ValueError("that would overlap another slot, or leave one with no time: slots must not overlap")
    if left:
        raise ValueError("the schedule was changed in the Anker app meanwhile: it is shown as it is now")
    return new


def save_body(site_id: str, now: dict[str, Any], info: dict[str, Any]) -> dict[str, Any]:
    """set_ems_mode's request as the app makes it: all that get_ems_mode gave, with this week."""
    sub = _dict(now.get("sub_mode"))
    return {"identifier_id": site_id, "scenario_type": 2, "region_type": 2, "mode_type": now["mode_type"], "is_off_grid": now.get("is_off_grid", False),
            "sub_mode": sub, "battery_reserve": sub.get("battery_reserve", 0), "use_time": now.get("use_time") or [],
            "custom_rate_plan_info": info, "last_mode_type": now["mode_type"], "enable_notify_device": True}


def x1_body(site_id: str, serial: str, mode: int, info: dict[str, Any], stamp: str) -> dict[str, Any]:
    """device_command's request as the app makes it for a custom plan: the mode and the plan alone, every other part null."""
    return {"station_id": site_id, "main_sn": serial, "time": stamp, "electricity_strategy": {"mode": mode, "custom_rate_plan_info": info},
            **dict.fromkeys(("add_diesel", "screen_setting", "utility_rate_plan", "ack_peak_valley", "advanced_setting", "heat_pump_setting",
                             "cls_reset", "off_grid_switching", "evcharger_setting")), "accuracy": 5, "version": "1.0.0"}


def ems_self(info: dict[str, Any]) -> bytes:
    """The X1's plan as its message carries it (tag, length, type, data): the same slots every day, charging (1) and
    self-consumption (2). ValueError for any other: how those are written is not known."""
    rows = _rows(info.get("custom_data_list"))
    week = rows[0].get("week") if len(rows) == 1 else None
    if not isinstance(week, list) or {_int(d) for d in week} != set(range(7)):
        raise ValueError("a plan that is not the same every day can only be changed in the Anker app")
    out = b""
    for r in _rows(rows[0].get("ranges")):
        s = _slot(r)
        if s is None or s.mode not in ("charge", "auto") or (s.mode == "charge" and s.soc is None):
            raise ValueError("a plan with other slots than charging and self-consumption can only be changed in the Anker app")
        out += bytes([1 if s.mode == "charge" else 2, *divmod(s.start_min, 60), *divmod(s.end_min, 60)])
        if s.mode == "charge":
            out += bytes([s.soc or 0]) + s.power_w.to_bytes(2, "little") + b"\0\0"
    if len(out) > 254:
        raise ValueError("the plan has too many slots")
    return b"\xa1\x01\x22\xa2\x02\x01\x01\xa3\x03\x01\x7f\x03\xa4" + bytes([len(out) + 1, 0]) + out


def x1_request(mqtt: dict[str, Any], model: str, serial: str, plan: bytes, mode: int, message_id: str, session: str, at: int) -> bytes:
    """The message that gives an X1 its plan (cmdId 33)."""
    trans = {"sn": serial, "subDeviceType": "ems", "subSn": serial, "messageId": message_id, "cmdId": 33,
             "config": {"ems_self": base64.b64encode(plan).decode(), "m": mode}, "startTime": 0, "duration": 0, "primary": 0, "type": 0}
    head = {"version": "1.0.0.1", "client_id": f"android-{mqtt['app_name']}-{mqtt['user_id']}-{mqtt.get('certificate_id')}", "sess_id": session, "msg_seq": 1,
            "seed": "", "timestamp": at, "cmd_status": 2, "cmd": 9, "sign_code": 0, "device_pn": model, "device_sn": serial}
    body = {"device_sn": serial, "account_id": mqtt["user_id"], "trans": base64.b64encode(json.dumps(trans, separators=(",", ":")).encode()).decode()}
    return json.dumps({"head": head, "payload": json.dumps(body, separators=(",", ":"))}, separators=(",", ":")).encode()


def x1_answer(payload: bytes, message_id: str) -> bool | None:
    """The X1's answer to that message: did it take the plan? None for anything else it sends."""
    try:
        trans = json.loads(base64.b64decode(_dict(json.loads(_dict(json.loads(payload)).get("payload") or "{}")).get("trans") or b""))
    except (ValueError, TypeError):
        return None
    got = _dict(trans)
    return bool(got["result"]) if got.get("messageId") == message_id and "result" in got else None


def _at(day: date, minutes: int, tz: tzinfo) -> datetime:
    if minutes == 1440:
        day, minutes = day + timedelta(days=1), 0
    return local_at(day, time(minutes // 60, minutes % 60), tz)      # (a time the clocks skip: the jump)


def segments(plan: Plan, now: datetime, hours: int, tz: tzinfo) -> list[dict[str, Any]]:
    """What the schedule does from now on, as the Plan screen's timeline takes it (instants, so a clock change is right).
    Nothing when the app has the battery in another mode: its schedule is then not followed."""
    if not plan.custom:
        return []
    now, day = now.astimezone(timezone.utc), now.astimezone(tz).date()         # (real hours, whatever the clocks do)
    end = now + timedelta(hours=hours)
    out: list[dict[str, Any]] = []
    while _at(day, 0, tz) < end:
        for s in plan.days[day.weekday()]:
            a, b = _at(day, s.start_min, tz), _at(day, s.end_min, tz)
            if b > now and a < end and a.timestamp() < b.timestamp():      # (not one wholly in the hour the clocks skip)
                new = {"start": a.isoformat(), "end": b.isoformat(), "mode": s.mode, "power_w": s.power_w, "soc": s.soc}
                if out and out[-1]["end"] == new["start"] and all(out[-1][k] == new[k] for k in ("mode", "power_w", "soc")):
                    out[-1]["end"] = new["end"]        # (the same thing going on, split at midnight or by the app: one bar)
                else:
                    out.append(new)
        day += timedelta(days=1)
    return out


def week_view(plan: Plan) -> list[dict[str, Any]]:
    """The week, days with the same slots together."""
    out: list[dict[str, Any]] = []
    for d, slots in enumerate(plan.days):
        rows = [s.view() for s in slots]
        same = next((g for g in out if g["slots"] == rows), None)
        if same is not None:
            same["days"].append(d)
        elif rows:
            out.append({"days": [d], "slots": rows})
    return out


def is_anker(dev: dict[str, Any]) -> bool:
    return str(dev.get("driver") or "").startswith("anker_") or str(dev.get("kind") or "").startswith("anker_")


def _same_serial(a: str, b: str) -> bool:
    """Modbus gives only the first 16 characters of the E5000 Pro's 17: one the start of the other is the same battery."""
    return len(a) >= 12 and len(b) >= 12 and (a.startswith(b) or b.startswith(a))


def match(devices: Iterable[dict[str, Any]], found: list[Site]) -> dict[str, int]:
    """Which site each of HomePower's Anker batteries is in: by serial, else (one with no serial saved) the only site left
    of its kind, when it is also the only such battery."""
    out: dict[str, int] = {}
    blank: dict[bool, list[str]] = {True: [], False: []}
    for d in devices:
        if not is_anker(d):
            continue
        serial = norm_serial((d.get("connection") or {}).get("serial"))
        if serial is None:
            blank[d.get("kind") == "anker_x1"].append(str(d["device_id"]))
            continue
        n = next((n for n, s in enumerate(found) if any(_same_serial(serial, sn) for _, sn in s.devices)), None)
        if n is not None:
            out[str(d["device_id"])] = n
    for x1, ids in blank.items():
        left = [n for n, s in enumerate(found) if n not in out.values() and s.x1 is x1 and s.model]
        if len(ids) == 1 and len(left) == 1:
            out[ids[0]] = left[0]
    return out
