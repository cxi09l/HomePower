"""Probe EcoFlow's developer (IoT Open) API for the batteries' saved schedules.

Stage A (always, read-only): device list, quota/all, and a by-name quota request for the schedule keys.
Stage B (--ask-report, owner's yes needed): asks each battery to REPORT (changes no setting):
  - ES5000 (EnergyStorage3 family): PROPERTY/ACTION cmdId 37 {"activeDisplayPropertyFullUpload": true}
    -> full DisplayPropertyUpload incl. bkwTimerTaskListReport (field 40)
  - STREAM Ultra X: ConfigRead cmdId 19 {"actionId": [129]} -> ConfigReadAck.readTimeTaskV2List (field 129)
  and records everything that arrives on the developer MQTT feed for 40 s, then reads quota/all again.

Keys are typed into hidden prompts (never printed or saved). Serial numbers are masked in the output.
Usage: ecoflow_schedule_probe.py <out_dir> [--ask-report] [--region eu|global|america]
"""

import asyncio
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import ssl
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
HOSTS = {"eu": "api-e.ecoflow.com", "america": "api-a.ecoflow.com", "global": "api.ecoflow.com"}
SCHEDULE_KEYS = ["bkwTimerTaskListReport", "bkwTimerTaskConfig", "cfgCfgTimeScheduleTask", "workMode", "aiScheduleData",
                 "readTimeTaskV2List", "currentTimeTaskV2Item", "timeTaskChangeCnt", "timeTaskConflictFlag", "timeTask",
                 "energyStrategyOperateMode", "peakShavingTaskCfg"]
SCHED_RX = re.compile(r"task|timer|sched|timetable|tou|strategy|workmode", re.I)


def flatten(obj, prefix=""):
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            out.update(flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = str(obj).lower() if isinstance(obj, bool) else str(obj)
    return out


def sign(params, ak, sk, nonce, ts):
    flat = flatten(params or {})
    base = "&".join(f"{k}={flat[k]}" for k in sorted(flat))
    tail = f"accessKey={ak}&nonce={nonce}&timestamp={ts}"
    return hmac.new(sk.encode(), (f"{base}&{tail}" if base else tail).encode(), hashlib.sha256).hexdigest()


def mask(text, sns):
    for i, sn in enumerate(sns):
        text = text.replace(sn, f"<sn{i}>")
    return text


class Api:
    def __init__(self, session, host, ak, sk):
        self.s, self.base, self.ak, self.sk = session, f"https://{host}", ak, sk

    async def call(self, method, path, params=None, body=None):
        signed = body if body is not None else params
        nonce, ts = str(secrets.randbelow(900000) + 100000), str(int(time.time() * 1000))
        headers = {"accessKey": self.ak, "nonce": nonce, "timestamp": ts, "sign": sign(signed, self.ak, self.sk, nonce, ts)}
        async with self.s.request(method, self.base + path, params=params if body is None else None, json=body,
                                  headers=headers) as r:
            return await r.json(content_type=None)


async def main(out_dir, ask_report, region):
    import aiohttp
    os.makedirs(out_dir, exist_ok=True)
    ak = getpass.getpass("EcoFlow developer Access Key (hidden): ").strip()
    sk = getpass.getpass("EcoFlow developer Secret Key (hidden): ").strip()
    log = open(os.path.join(out_dir, "probe_log.jsonl"), "a", encoding="utf-8")
    async with aiohttp.ClientSession() as session:
        api = Api(session, HOSTS[region], ak, sk)
        devs = (await api.call("GET", "/iot-open/sign/device/list")).get("data") or []
        sns = [d.get("sn", "") for d in devs]
        print(f"\n== {len(devs)} devices")
        for i, d in enumerate(devs):
            print(f"  <sn{i}> {d.get('productName')} online={d.get('online')}")
        results = {}
        for i, d in enumerate(devs):
            sn = d["sn"]
            qa = await api.call("GET", "/iot-open/sign/device/quota/all", {"sn": sn})
            byname = await api.call("POST", "/iot-open/sign/device/quota", body={"sn": sn, "params": {"quotas": SCHEDULE_KEYS}})
            results[f"sn{i}"] = {"product": d.get("productName"), "quota_all": qa, "by_name": byname}
            data = qa.get("data") if isinstance(qa, dict) else None
            keys = list(data) if isinstance(data, dict) else []
            print(f"\n== <sn{i}> {d.get('productName')}: quota/all code={qa.get('code')} keys={len(keys)}")
            for k in keys:
                if SCHED_RX.search(k):
                    print("   ", k, "=", mask(json.dumps(data[k]), sns)[:400])
            print(f"   by-name request: code={byname.get('code')} msg={byname.get('message')} ->",
                  mask(json.dumps(byname.get('data')), sns)[:800])
        json.dump(json.loads(mask(json.dumps(results), sns)), open(os.path.join(out_dir, "stageA.json"), "w", encoding="utf-8"), indent=1)

        if not ask_report:
            print("\nStage A done (read-only). Stage B not run.")
            return

        import paho.mqtt.client as mqtt
        cert = (await api.call("GET", "/iot-open/sign/certification")).get("data") or {}
        acct = cert.get("certificateAccount")
        got = []

        def on_msg(_c, _u, msg):
            try:
                payload = json.loads(msg.payload)
            except Exception:  # noqa: BLE001
                payload = msg.payload.hex()
            rec = {"t": time.strftime("%H:%M:%S"), "topic": mask(msg.topic, sns + [acct or ""]), "payload": payload}
            got.append(rec)
            log.write(mask(json.dumps(rec), sns + [acct or ""]) + "\n"); log.flush()
            text = json.dumps(payload)
            if SCHED_RX.search(text):
                print("  MQTT", rec["t"], rec["topic"], mask(text, sns)[:600])

        cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"probe-{secrets.token_hex(4)}")
        cli.username_pw_set(acct, cert.get("certificatePassword"))
        cli.tls_set_context(ssl.create_default_context())
        cli.on_message = on_msg
        cli.connect(cert.get("url"), int(cert.get("port", 8883)))
        cli.loop_start()
        for sn in sns:
            for kind in ("quota", "status", "set_reply", "get_reply"):
                cli.subscribe(f"/open/{acct}/{sn}/{kind}", 1)
        await asyncio.sleep(3)
        for i, d in enumerate(devs):
            name = (d.get("productName") or "").lower()
            if "ultra" in name or "stream" in name:
                cmd = {"cmdId": 19, "params": {"actionId": [129]}}
            else:
                cmd = {"cmdId": 37, "params": {"activeDisplayPropertyFullUpload": True}}
            body = {"sn": d["sn"], "cmdFunc": 254, "dirDest": 1, "dirSrc": 1, "dest": 2, "needAck": True, **cmd}
            r = await api.call("PUT", "/iot-open/sign/device/quota", body=body)
            print(f"\n== asked <sn{i}> {d.get('productName')} to report: cmdId {cmd['cmdId']} {cmd['params']} -> code={r.get('code')} {r.get('message')}")
        await asyncio.sleep(40)
        cli.loop_stop(); cli.disconnect()
        print(f"\n{len(got)} MQTT messages recorded")
        for i, d in enumerate(devs):
            qa = await api.call("GET", "/iot-open/sign/device/quota/all", {"sn": d["sn"]})
            data = qa.get("data") if isinstance(qa, dict) else {}
            print(f"== after: <sn{i}> quota/all keys={len(data or {})}",
                  [k for k in (data or {}) if SCHED_RX.search(k)])
            results[f"sn{i}"]["quota_all_after"] = qa
        json.dump(json.loads(mask(json.dumps(results), sns)), open(os.path.join(out_dir, "stageB.json"), "w", encoding="utf-8"), indent=1)


if __name__ == "__main__":
    reg = sys.argv[sys.argv.index("--region") + 1] if "--region" in sys.argv else "eu"
    asyncio.run(main(sys.argv[1], "--ask-report" in sys.argv, reg))
