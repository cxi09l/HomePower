// Settings > System > Add Home Power as a dashboard (#691): Home Assistant offers only dashboards as the default, so the page
// makes one through Home Assistant's own dashboard calls, once, with the strategy that shows the page.
import fs from "fs";
import { JSDOM } from "jsdom";
import path from "path";
import { fileURLToPath, pathToFileURL } from "url";
const HERE = path.dirname(fileURLToPath(import.meta.url));
const PANEL = pathToFileURL(path.join(HERE, "..", "..", "custom_components", "homepower", "frontend", "homepower-panel.js")).href;
const payload = JSON.parse(fs.readFileSync(path.join(HERE, "payload.json"), "utf8"));
const w = new JSDOM("<body></body>", { url: "http://localhost/" }).window;
for (const k of ["HTMLElement", "customElements", "document", "MouseEvent", "Event"]) globalThis[k] = w[k];
Object.defineProperty(globalThis, "localStorage", { value: w.localStorage, configurable: true });
Object.defineProperty(globalThis, "navigator", { value: {}, configurable: true });
globalThis.alert = () => {}; globalThis.confirm = () => true;
process.on("unhandledRejection", (e) => { console.log("UNHANDLED", e && e.stack); process.exitCode = 1; });
await import(`${PANEL}?v=1`);
let failures = 0;
const must = (n, ok, x = "") => { console.log(ok ? "ok  " : "FAIL", n, ok ? "" : x); if (!ok) failures++; };
const calls = [];
let dashboards = [{ url_path: "lovelace-house" }], refuse = null;
const el = document.createElement("homepower-panel"); document.body.appendChild(el);
el.hass = { states: {}, connection: { subscribeMessage: () => Promise.resolve(() => {}) },
  callWS: async (m) => {
    if (m.type === "homepower/get") return payload.get;
    if (m.type.startsWith("lovelace/")) {
      calls.push(m);
      if (refuse === m.type) throw new Error("Unauthorized <x>");
      if (m.type === "lovelace/dashboards/list") return dashboards;
      if (m.type === "lovelace/dashboards/create") { dashboards = [...dashboards, { url_path: m.url_path }]; return { id: m.url_path, ...m }; }
    }
    return {};
  } };
await new Promise((r) => setTimeout(r, 200));
el.tab = "settings"; el._render(); await el._tabLoad(); await new Promise((r) => setTimeout(r, 50));
const click = async () => {
  el.shadowRoot.querySelector('[data-act="add-dashboard"]').dispatchEvent(new w.MouseEvent("click", { bubbles: true, composed: true }));
  await new Promise((r) => setTimeout(r, 50));
};
const msg = () => el.shadowRoot.getElementById("db-msg").textContent;
must("the button is in Settings > System", !!el.shadowRoot.querySelector('.setpane[data-sub="system"] [data-act="add-dashboard"]'));
await click();
const create = calls.find((c) => c.type === "lovelace/dashboards/create"), save = calls.find((c) => c.type === "lovelace/config/save");
must("makes an admin-only dashboard, not in the sidebar (the panel already is)", !!create && create.url_path === "home-power" &&
  create.mode === "storage" && create.require_admin === true && create.show_in_sidebar === false && create.title === "Home Power", JSON.stringify(create));
must("whose configuration is the Home Power strategy", !!save && save.url_path === "home-power" && save.config.strategy.type === "custom:homepower", JSON.stringify(save));
must("and says how to make it the default", /Set as default/.test(msg()), msg());
calls.length = 0;
await click();
must("pressed again: not made twice, its configuration put back", !calls.some((c) => c.type === "lovelace/dashboards/create") &&
  calls.some((c) => c.type === "lovelace/config/save"), JSON.stringify(calls));
for (const step of ["lovelace/dashboards/list", "lovelace/dashboards/create", "lovelace/config/save"]) {
  dashboards = []; refuse = step; calls.length = 0;
  await click();
  must(`a refused ${step} is shown and stops there`, /Unauthorized <x>/.test(msg()) && !/Set as default/.test(msg()) &&
    calls[calls.length - 1].type === step, msg());
}
process.exit(failures ? 1 : 0);
