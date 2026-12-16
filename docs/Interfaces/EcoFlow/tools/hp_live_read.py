"""Read-only check of HomePower's new EcoFlow app client against the real cloud: logs in, reads both schedules, prints them
with serials and names left out. Nothing is sent to a battery except the 'send me your report' requests the app also sends."""
import asyncio, getpass, importlib, pkgutil, sys, types, re
PKG = r"C:\Code\HomePower\custom_components\homepower"
sys.path.insert(0, PKG)
hp = types.ModuleType("hp"); hp.__path__ = [PKG]; sys.modules["hp"] = hp
core = importlib.import_module("core"); sys.modules["hp.core"] = core
for m in pkgutil.iter_modules(core.__path__):
    sys.modules[f"hp.core.{m.name}"] = importlib.import_module(f"core.{m.name}")
from hp.drivers import ecoflow_app_cloud as C
import aiohttp, time

async def main():
    email = input("EcoFlow app email: ").strip()
    pw = getpass.getpass("EcoFlow app password (hidden): ")
    async with aiohttp.ClientSession() as s:
        c = C.EcoFlowAppCloud(s, email, pw)
        t0 = time.monotonic()
        found = await c.read()
        print(f"read in {time.monotonic() - t0:.1f} s")
        for n, b in enumerate(found):
            print(f"battery {n}: family={b.family!r} online={b.online} scheduled={b.scheduled} tasks={'none read' if b.tasks is None else len(b.tasks)}")
            for t in b.tasks or []:
                v = t.view(); print("   ", {k: v[k] for k in ("index", "enabled", "running", "kind", "days", "start", "end", "soc", "limit_w", "home_w")})
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
asyncio.run(main())
