"""Long-running EcoFlow app-API session: sign in once (email + hidden password), keep the app MQTT open, record
every report, and publish commands that appear as files in <out>/cmd/*.json.

A command file: {"dev": "ultra"|"es", "cmd_func": 254, "cmd_id": 19, "pdata_hex": "...", "dest": 2, "version": 3}
It is published to /app/<userId>/<sn>/thing/property/set once, then renamed to .sent. Everything received goes to
<out>/session.jsonl (serials, user id masked). Devices are named "ultra" (STREAM Ultra*) and "es" (the other).
Stop with Ctrl-C. Usage: ecoflow_app_session.py <out_dir> [--host api.ecoflow.com]
"""

import base64
import getpass
import glob
import json
import os
import random
import ssl
import sys
import time
import urllib.parse
import urllib.request
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecoflow_app_probe import headers, tree  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def vi(n):
    o = b""
    while True:
        b, n = n & 0x7F, n >> 7
        if n:
            o += bytes([b | 0x80])
        else:
            return o + bytes([b])


def fld(no, val):
    if isinstance(val, (bytes, bytearray)):
        return vi(no << 3 | 2) + vi(len(val)) + bytes(val)
    if isinstance(val, str):
        return fld(no, val.encode())
    return vi(no << 3) + vi(val)


def envelope(pdata, sn, cmd_func, cmd_id, dest=2, version=3):
    seq = random.randint(100000, 2**31 - 1)
    h = (fld(1, pdata) + fld(2, 32) + fld(3, dest) + fld(4, 1) + fld(5, 1) + fld(8, cmd_func) + fld(9, cmd_id)
         + fld(10, len(pdata)) + fld(11, 1) + fld(14, seq) + fld(16, version) + fld(17, 1) + fld(23, "Android")
         + fld(25, sn))
    return fld(1, h), seq


def main(out, host):
    os.makedirs(os.path.join(out, "cmd"), exist_ok=True)
    email = input("EcoFlow app email: ").strip()
    pw = getpass.getpass("EcoFlow app password (hidden): ")
    hdrs = {"lang": "en_US", "content-type": "application/json", "User-Agent": "okhttp/4.12.0"}

    def http(path, params=None, post=None):
        url = f"https://{host}{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, data=None if post is None else json.dumps(post).encode(), headers=hdrs,
                                     method="GET" if post is None else "POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read())

    r = http("/auth/login", post={"email": email, "password": base64.b64encode(pw.encode()).decode(),
                                  "scene": "IOT_APP", "userType": "ECOFLOW"})
    del pw
    if str(r.get("code")) != "0":
        print("login refused:", r.get("code"), r.get("message")); return
    token, uid = r["data"]["token"], str(r["data"]["user"]["userId"])
    hdrs["Authorization"] = f"Bearer {token}"
    devs = http("/app/user/device/list").get("data") or []
    names = {}
    for d in devs:
        names["ultra" if "ultra" in (d.get("deviceName") or "").lower() else "es"] = d["sn"]
    secrets_ = [(token, "<token>"), (uid, "<user>"), (email, "<email>")] + [(sn, f"<{n}>") for n, sn in names.items()]

    def mask(t):
        for s, rep in secrets_:
            t = t.replace(s, rep)
        return t

    c = http("/iot-auth/app/certification", params={"userId": uid}).get("data") or {}
    secrets_.append((c.get("certificateAccount", "x" * 40), "<mqttuser>"))
    import paho.mqtt.client as mqtt
    log = open(os.path.join(out, "session.jsonl"), "a", encoding="utf-8")

    def on_msg(_c, _u, msg):
        rec = {"t": time.strftime("%H:%M:%S"), "topic": mask(msg.topic)}
        try:
            rec["json"] = json.loads(msg.payload)
        except Exception:  # noqa: BLE001
            try:
                rec["headers"] = []
                for h in headers(msg.payload):
                    hd = {k: v for k, v in h.items() if not isinstance(v, bytes)}
                    hd["pdata_hex"] = h["pdata"].hex(); hd["pdata_tree"] = tree(h["pdata"])
                    rec["headers"].append(hd)
            except Exception as err:  # noqa: BLE001
                rec["raw"] = msg.payload.hex(); rec["err"] = str(err)
        log.write(mask(json.dumps(rec, default=str)) + "\n"); log.flush()
        ids = [(h.get("cmd_func"), h.get("cmd_id")) for h in rec.get("headers", [])]
        if "reply" in msg.topic or any(i[1] in (20, 18, 38, 37) for i in ids if i[0] == 254):
            print("<-", rec["t"], mask(msg.topic), ids, mask(json.dumps(rec.get("headers") or rec.get("json"), default=str))[:400])

    cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"ANDROID_{str(uuid.uuid4()).upper()}_{uid}")
    cli.username_pw_set(c["certificateAccount"], c["certificatePassword"])
    cli.tls_set_context(ssl.create_default_context())
    cli.on_message = on_msg
    cli.connect(c["url"], int(c.get("port", 8883)))
    cli.loop_start()
    for sn in names.values():
        for t in (f"/app/device/property/{sn}", f"/app/{uid}/{sn}/thing/property/get_reply",
                  f"/app/{uid}/{sn}/thing/property/set_reply"):
            cli.subscribe(t, 1)
    print("signed in; devices:", sorted(names), "- waiting for command files (Ctrl-C to stop)")
    try:
        while True:
            for f in sorted(glob.glob(os.path.join(out, "cmd", "*.json"))):
                cmd = json.load(open(f, encoding="utf-8"))
                sn = names[cmd["dev"]]
                pdata = bytes.fromhex(cmd["pdata_hex"])
                payload, seq = envelope(pdata, sn, cmd["cmd_func"], cmd["cmd_id"], cmd.get("dest", 2), cmd.get("version", 3))
                cli.publish(f"/app/{uid}/{sn}/thing/property/set", payload, qos=1)
                print("->", time.strftime("%H:%M:%S"), os.path.basename(f), cmd["dev"], cmd["cmd_func"], cmd["cmd_id"],
                      cmd["pdata_hex"][:80], "seq", seq)
                log.write(json.dumps({"t": time.strftime("%H:%M:%S"), "sent": os.path.basename(f), **{k: v for k, v in cmd.items()}}) + "\n")
                os.replace(f, f + ".sent")
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    cli.loop_stop(); cli.disconnect()


if __name__ == "__main__":
    a = sys.argv
    main(a[1], a[a.index("--host") + 1] if "--host" in a else "api.ecoflow.com")
