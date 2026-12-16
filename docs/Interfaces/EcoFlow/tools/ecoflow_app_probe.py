"""Read-only probe of EcoFlow's APP (private) API, signing in like the EcoFlow app (email + password).

Does, all read-only:
  1. POST /auth/login (password base64, as the app does) -> token, userId
  2. device list + per-device property/quota/task GETs the app uses; prints schedule-looking keys
  3. /iot-auth/app/certification -> app MQTT login; listens (subscribe only, publishes nothing) for 90 s on
     /app/device/property/<sn> and the get_reply / set_reply topics, decoding the protobuf envelope.
The email and password go into hidden prompts and are never printed or saved. Serials, user id and tokens are masked
in everything printed or written. Usage: ecoflow_app_probe.py <out_dir> [--host api.ecoflow.com] [--listen 90]
"""

import base64
import getpass
import json
import os
import re
import ssl
import sys
import time
import uuid

sys.stdout.reconfigure(encoding="utf-8")
SCHED_RX = re.compile(r"task|timer|sched|timetable|tou|strategy|workmode", re.I)


# ---------- protobuf wire decoding (no schema needed) ----------
def varint(b, i):
    r = s = 0
    while True:
        c = b[i]; i += 1
        r |= (c & 0x7F) << s; s += 7
        if c < 0x80:
            return r, i


def fields(b):
    """[(field_no, wire_type, value)] or raise."""
    out, i = [], 0
    while i < len(b):
        key, i = varint(b, i)
        f, wt = key >> 3, key & 7
        if f == 0:
            raise ValueError("field 0")
        if wt == 0:
            v, i = varint(b, i)
        elif wt == 1:
            v, i = b[i:i + 8], i + 8
        elif wt == 5:
            v, i = b[i:i + 4], i + 4
        elif wt == 2:
            n, i = varint(b, i); v, i = b[i:i + n], i + n
            if i > len(b):
                raise ValueError("overrun")
        else:
            raise ValueError(f"wire type {wt}")
        out.append((f, wt, v))
    return out


def tree(b, depth=0):
    """Best-effort nested decode: {field: value or [values]}."""
    try:
        fs = fields(b)
    except Exception:  # noqa: BLE001
        return None
    d = {}
    for f, wt, v in fs:
        if wt == 2:
            sub = tree(v, depth + 1) if depth < 6 and v else None
            if sub is None:
                try:
                    v = v.decode("utf-8") if v and all(32 <= c < 127 for c in v) else v.hex()
                except Exception:  # noqa: BLE001
                    v = v.hex()
            else:
                v = sub
        elif wt in (1, 5):
            v = v.hex()
        d.setdefault(str(f), []).append(v)
    return {k: (v[0] if len(v) == 1 else v) for k, v in d.items()}


HEADER = {1: "pdata", 2: "src", 3: "dest", 4: "d_src", 5: "d_dest", 6: "enc_type", 7: "check_type", 8: "cmd_func",
          9: "cmd_id", 10: "data_len", 11: "need_ack", 12: "is_ack", 14: "seq", 15: "product_id", 16: "version",
          17: "payload_ver", 18: "time_snap", 19: "is_rw_cmd", 20: "is_queue", 21: "ack_type", 22: "code", 23: "from",
          24: "module_sn", 25: "device_sn"}


def headers(payload):
    """HeaderMessage {repeated Header header = 1} -> list of dicts, pdata un-XORed when enc_type 1."""
    out = []
    for f, wt, v in fields(payload):
        if f != 1 or wt != 2:
            continue
        h = {}
        for hf, hwt, hv in fields(v):
            h[HEADER.get(hf, str(hf))] = hv
        pd = h.get("pdata", b"") or b""
        if h.get("enc_type") == 1 and pd:
            k = h.get("seq", 0) & 0xFF
            pd = bytes(c ^ k for c in pd)
        h["pdata"] = pd
        out.append(h)
    return out


# ---------- masking ----------
SECRETS = []


def mask(text):
    for i, s in enumerate(SECRETS):
        if s:
            text = text.replace(s, f"<id{i}>")
    return text


def main(out_dir, host, listen):
    import urllib.parse
    import urllib.request
    os.makedirs(out_dir, exist_ok=True)
    email = input("EcoFlow app email: ").strip()
    pw = getpass.getpass("EcoFlow app password (hidden): ")
    hdrs = {"lang": "en_US", "content-type": "application/json", "User-Agent": "okhttp/4.12.0"}

    def http(path, params=None, post=None):
        url = f"https://{host}{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, data=None if post is None else json.dumps(post).encode(), headers=hdrs,
                                     method="GET" if post is None else "POST")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                body, code = resp.read(), resp.status
        except urllib.error.HTTPError as err:
            body, code = err.read(), err.code
        try:
            return json.loads(body)
        except Exception:  # noqa: BLE001
            return {"http": code, "text": body[:300].decode("utf-8", "replace")}

    r = http("/auth/login", post={"email": email, "password": base64.b64encode(pw.encode()).decode(),
                                  "scene": "IOT_APP", "userType": "ECOFLOW"})
    del pw
    if str(r.get("code")) != "0":
        print("login refused:", r.get("code"), r.get("message")); return
    token, uid = r["data"]["token"], str(r["data"]["user"]["userId"])
    SECRETS.extend([token, uid, email])
    hdrs["Authorization"] = f"Bearer {token}"
    print(f"logged in (user <id1>) on {host}")
    found = {}

    def get(path, params=None, post=None):
        try:
            return http(path, params, post)
        except Exception as err:  # noqa: BLE001
            return {"error": str(err)[:200]}

    dl = get("/app/user/device/list")
    if str(dl.get("code")) != "0":
        dl = get("/app/user/device/list", post={})
    found["device_list"] = dl
    devs = dl.get("data") or []
    if isinstance(devs, dict):
        devs = devs.get("list") or devs.get("records") or next((v for v in devs.values() if isinstance(v, list)), [])
    sns = []
    for d in devs:
        sn = d.get("sn") or d.get("deviceSn") or ""
        if sn:
            sns.append(sn); SECRETS.append(sn)
    print(f"device list: code={dl.get('code')} {len(sns)} devices")
    for d in devs:
        print("  ", mask(f"{d.get('sn') or d.get('deviceSn')} {d.get('deviceName') or d.get('name')} "
                         f"{d.get('productName') or ''} model={d.get('model')} productType={d.get('productType')} online={d.get('online')}"))

    for sn in sns:
        for path, kw in [("/app/user/device/quota", {"params": {"sn": sn}}),
                         ("/iot-service/app/device/property/initData", {"params": {"sn": sn}}),
                         ("/app/device/property/listDeviceProperty", {"params": {"sn": sn}}),
                         ("/iot-service/device/task/list", {"params": {"sn": sn}}),
                         ("/iot-service/device/property", {"params": {"sn": sn}})]:
            res = get(path, kw["params"])
            found[f"{mask(sn)} {path}"] = res
            data = res.get("data") if isinstance(res, dict) else None
            txt = json.dumps(data) if data is not None else ""
            hits = sorted(set(m.group(0) for m in re.finditer(r'"([A-Za-z0-9_.]*(?:[Tt]ask|[Tt]imer|[Ss]ched|[Ss]trategy|workMode)[A-Za-z0-9_.]*)"', txt)))[:25]
            print(f"\n{mask(sn)} GET {path}: code={res.get('code')} msg={str(res.get('message'))[:60]} size={len(txt)}"
                  + (f"\n    keys: {hits}" if hits else ""))
    json.dump(json.loads(mask(json.dumps(found, default=str))), open(os.path.join(out_dir, "app_http.json"), "w", encoding="utf-8"), indent=1)

    cert = get("/iot-auth/app/certification", params={"userId": uid})
    c = cert.get("data") or {}
    if not c:
        print("no MQTT certificate:", cert.get("code"), cert.get("message")); return
    SECRETS.append(c.get("certificateAccount", ""))
    import paho.mqtt.client as mqtt
    log = open(os.path.join(out_dir, "app_mqtt.jsonl"), "a", encoding="utf-8")
    count = {}

    def on_msg(_c, _u, msg):
        topic = mask(msg.topic)
        rec = {"t": time.strftime("%H:%M:%S"), "topic": topic}
        try:
            rec["json"] = json.loads(msg.payload)
        except Exception:  # noqa: BLE001
            try:
                hs = headers(msg.payload)
                rec["headers"] = [{k: (v if not isinstance(v, bytes) else None) for k, v in h.items()} for h in hs]
                for h, hd in zip(hs, rec["headers"]):
                    hd["pdata_hex"] = h["pdata"].hex()
                    hd["pdata_tree"] = tree(h["pdata"])
                    hd.pop("device_sn", None); hd.pop("module_sn", None)
            except Exception as err:  # noqa: BLE001
                rec["raw"] = msg.payload.hex(); rec["err"] = str(err)
        line = mask(json.dumps(rec, default=str))
        log.write(line + "\n"); log.flush()
        key = (topic, tuple((h.get("cmd_func"), h.get("cmd_id")) for h in rec.get("headers", [])))
        count[key] = count.get(key, 0) + 1
        if count[key] <= 3:
            print("MQTT", rec["t"], topic, [(h.get("cmd_func"), h.get("cmd_id"), len(h.get("pdata_hex", "")) // 2)
                                            for h in rec.get("headers", [])] or line[:300])

    cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"ANDROID_{str(uuid.uuid4()).upper()}_{uid}")
    cli.username_pw_set(c["certificateAccount"], c["certificatePassword"])
    cli.tls_set_context(ssl.create_default_context())
    cli.on_message = on_msg
    cli.connect(c["url"], int(c.get("port", 8883)))
    cli.loop_start()
    for sn in sns:
        for t in (f"/app/device/property/{sn}", f"/app/{uid}/{sn}/thing/property/get_reply",
                  f"/app/{uid}/{sn}/thing/property/set_reply"):
            cli.subscribe(t, 1)
    print(f"\nlistening {listen}s (subscribe only)...")
    time.sleep(listen)
    cli.loop_stop(); cli.disconnect()
    print("\nmessage counts:")
    for k, v in count.items():
        print("  ", v, k)


if __name__ == "__main__":
    a = sys.argv
    main(a[1], a[a.index("--host") + 1] if "--host" in a else "api.ecoflow.com",
         int(a[a.index("--listen") + 1]) if "--listen" in a else 90)
