// Every tab, drawn 3000 times from the real payload with values nulled or removed at random (Home Assistant sends a NaN as
// null): the page must never come out blank. A drawing error shows a message instead (see _render). Half the draws null only
// single values (a number or text, as Home Assistant sends them): those must draw with no error at all, the tab's message
// included (a tab replaced by "could not be shown" is broken for the user even though the page is not blank).
import fs from "fs";
import { JSDOM } from "jsdom";
import path from "path";
import { fileURLToPath, pathToFileURL } from "url";
const HERE = path.dirname(fileURLToPath(import.meta.url));
const PANEL = pathToFileURL(path.join(HERE, "..", "..", "custom_components", "homepower", "frontend", "homepower-panel.js")).href;
const payload = JSON.parse(fs.readFileSync(process.argv[2] || path.join(HERE, "payload.json"), "utf8"));
const w = new JSDOM("<body></body>", { url: "http://localhost/" }).window;
for (const k of ["HTMLElement", "customElements", "document", "MouseEvent", "Event"]) globalThis[k] = w[k];
Object.defineProperty(globalThis, "localStorage", { value: w.localStorage, configurable: true });
Object.defineProperty(globalThis, "navigator", { value: {}, configurable: true });
globalThis.alert = () => {}; globalThis.confirm = () => true;
let drawErr = null;
console.error = (...a) => { drawErr = a.find((x) => x instanceof Error) || drawErr; };   // _render's report of a drawing error
await import(`${PANEL}?v=f`); await customElements.get("homepower-panel").ready;
const el = document.createElement("homepower-panel"); document.body.appendChild(el);
const clone = (x) => JSON.parse(JSON.stringify(x));
el.hass = { states: {}, language: "en", callWS: async (m) => m.type === "homepower/get" ? clone(payload.get) : {}, connection: { subscribeMessage: () => Promise.resolve(() => {}) } };
await new Promise((r) => setTimeout(r, 200));
let seed = 7; const rnd = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff);
const junk = [null];
function mutate(o, depth = 0) {
  if (!o || typeof o !== "object" || depth > 4) return;
  for (const k of Object.keys(o)) {
    const r = rnd();
    if (r < 0.06) o[k] = junk[Math.floor(rnd() * junk.length)];
    else if (r < 0.09) delete o[k];
    else mutate(o[k], depth + 1);
  }
}
function nullValues(o, depth = 0) {          // only single values: never a whole list entry or object
  if (!o || typeof o !== "object" || depth > 7) return;
  for (const k of Object.keys(o)) {
    if (o[k] !== null && typeof o[k] === "object") nullValues(o[k], depth + 1);
    else if (typeof o[k] !== "boolean" && rnd() < 0.15) o[k] = null;
  }
}
const found = new Map();
const tabs = ["overview", "flow", "plan", "schedules", "inverters", "meters", "ihd", "sockets", "insights", "diagnostics", "settings"];
for (let i = 0; i < 3000; i++) {
  const values = i % 2 === 1, change = values ? nullValues : mutate;
  const live = clone(payload.get.live); change(live);
  el.live = live; el.data = clone(payload.get); el.data.live = live;
  if (rnd() < 0.3) change(el.data.devices);
  el.tab = tabs[i % tabs.length]; el._lastHtml = null; el._lastDrawError = null; drawErr = null;
  let key = null;
  try { el._render(); } catch (e) { key = "escaped _render: " + String(e) + " " + ((e.stack || "").split("\n").slice(1, 3).join(" ")); }
  if (!key && values && drawErr) key = `${el.tab}: a null value broke the tab: ${drawErr} ${((drawErr.stack || "").split("\n")[1] || "").trim()}`;
  const app = el.shadowRoot.getElementById("app");
  if (!key && !(app && app.textContent.trim() && app.querySelector("nav"))) key = `blank ${el.tab} page`;
  if (key) found.set(key, (found.get(key) || 0) + 1);
}
for (const [k, n] of found) console.log("FAIL", n, k);
console.log(found.size ? "FAIL" : "ok  ", "3000 random renders: never blank, never an escaped error");
process.exit(found.size ? 1 : 0);
