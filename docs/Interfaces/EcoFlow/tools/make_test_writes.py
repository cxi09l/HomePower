"""Build HomePower-side schedule test writes from the captured app writes (serials are taken from the capture's raw
hex and never printed). Usage: make_test_writes.py <out_dir> ultra <limit_w> | es <limit_w> | es-restore"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecoflow_app_probe import fields  # noqa: E402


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
    return vi(no << 3) + vi(val)


def last_app_write(out, dev, cmd_id, before="15:31:00"):
    found = None
    for line in open(os.path.join(out, "session.jsonl"), encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if r.get("t", "99") >= before or not r.get("topic", "").endswith(f"<{dev}>/thing/property/set"):
            continue
        for h in r.get("headers", []):
            if h.get("cmd_id") == cmd_id and not h.get("is_ack") and h.get("pdata_hex"):
                t = h.get("pdata_tree") or {}
                if (cmd_id == 17 and "595" in t) or (cmd_id == 38 and t.get("1") == 39):
                    found = bytes.fromhex(h["pdata_hex"])
    return found


def sn_from_ultra_write(p):
    for f, wt, v in fields(p):
        if f == 595:
            row = fields(v)[0][2]
            for rf, _, rv in fields(row):
                if rf == 11:
                    for cf, _, cv in fields(rv):
                        if cf == 3:
                            return fields(cv)[0][2]
    raise SystemExit("no serial in capture")


def main(out, what, arg=None, dry=None):
    cmd_dir = os.path.join(out, "cmd")
    stamp = time.strftime("%H%M%S")
    if what == "ultra":
        sn = sn_from_ultra_write(last_app_write(out, "ultra", 17))
        dts = fld(1, sn) + fld(2, 100) + fld(3, int(arg))
        chg = fld(1, 1) + fld(3, dts)
        # task 4 exactly as reported (off: no field 4), 18:00-21:30, charge to 100 %, only the limit changes
        row = (fld(2, 2) + fld(3, 4) + fld(5, 0) + fld(8, 1) + fld(9, 0) + fld(10, vi((1290 << 16) | 1080))
               + fld(11, chg) + fld(12, 0))
        pdata = fld(6, int(time.time())) + fld(595, fld(1, row))
        cmd = {"dev": "ultra", "cmd_func": 254, "cmd_id": 17, "pdata_hex": pdata.hex(), "dest": 2, "version": 3}
        name = f"{stamp}_hp_ultra_task4_{arg}W.json"
    elif what in ("es", "es-restore"):
        base_file = os.path.join(out, "es_base.hex")
        if not os.path.exists(base_file):
            open(base_file, "w").write(last_app_write(out, "es", 38).hex())
        base = bytes.fromhex(open(base_file).read())
        if what == "es":
            # in the app's last full list, slot 1's limit (1000 W = 18 e8 07) -> arg W (must also be a 2-byte varint)
            new = vi(int(arg))
            assert len(new) == 2, "limit must encode in 2 bytes (128..16383)"
            row1_at = base.find(bytes.fromhex("080210011801"))   # isCfg 2, index 1, isEnable 1
            lim_at = base.find(bytes.fromhex("18e807"), row1_at)
            assert row1_at >= 0 and lim_at > row1_at and lim_at < base.find(bytes.fromhex("080210021801")), "slot 1 limit not found"
            pdata = base[:lim_at + 1] + new + base[lim_at + 3:]
            name = f"{stamp}_hp_es_slot1_{arg}W.json"
        else:
            pdata = base
            name = f"{stamp}_hp_es_restore.json"
        cmd = {"dev": "es", "cmd_func": 254, "cmd_id": 38, "pdata_hex": pdata.hex(), "dest": 2, "version": 3}
    else:
        raise SystemExit("what?")
    if dry:
        from ecoflow_app_probe import tree
        t = tree(bytes.fromhex(cmd["pdata_hex"]))
        print("DRY", name, json.dumps(t).replace(sn_mask_src(cmd), "<sn>") if False else mask_tree(t))
        return
    json.dump(cmd, open(os.path.join(cmd_dir, name + ".tmp"), "w"))
    os.replace(os.path.join(cmd_dir, name + ".tmp"), os.path.join(cmd_dir, name))
    print("queued", name, len(bytes.fromhex(cmd["pdata_hex"])), "bytes")


def mask_tree(t):
    import re
    return re.sub(r'"[A-Z0-9]{16}"', '"<sn>"', json.dumps(t))


if __name__ == "__main__":
    main(*sys.argv[1:])
