import fs from "fs";
import { JSDOM } from "jsdom";
import path from "path";
import { fileURLToPath, pathToFileURL } from "url";
const HERE = path.dirname(fileURLToPath(import.meta.url));
const PANEL = pathToFileURL(path.join(HERE, "..", "..", "custom_components", "homepower", "frontend", "homepower-panel.js")).href;
const payload = JSON.parse(fs.readFileSync(process.argv[2] || path.join(HERE, "payload.json"), "utf8"));
const w = new JSDOM("<body></body>", { url: "http://localhost/" }).window;
for (const k of ["HTMLElement", "customElements", "document", "MouseEvent", "Event", "MutationObserver"]) globalThis[k] = w[k];
Object.defineProperty(globalThis, "localStorage", { value: w.localStorage, configurable: true });
Object.defineProperty(globalThis, "navigator", { value: {}, configurable: true });
globalThis.alert = () => {}; globalThis.confirm = () => true; console.error = () => {};
await import(`${PANEL}?v=a`); await customElements.get("homepower-panel").ready;
const el = document.createElement("homepower-panel"); document.body.appendChild(el);
const clone = (x) => JSON.parse(JSON.stringify(x));
el.hass = { states: {}, language: "en", callWS: async (m) => m.type === "homepower/get" ? clone(payload.get) : (payload[m.type.split("/")[1]] || {}), connection: { subscribeMessage: () => Promise.resolve(() => {}) } };
await new Promise((r) => setTimeout(r, 300));
const found = new Map();
const name = (n) => (n.getAttribute("aria-label") || n.getAttribute("title") || n.textContent || "").trim();
for (const tab of ["overview", "flow", "plan", "schedules", "inverters", "meters", "ihd", "sockets", "insights", "diagnostics", "settings"]) {
  el.tab = tab; el._lastHtml = null; el._render(); await new Promise((r) => setTimeout(r, 50));
  const root = el.shadowRoot;
  for (const b of root.querySelectorAll("button, [role=button], a[href], ha-icon-button, mwc-icon-button")) {
    if (!name(b)) { const k = `${tab}: button/link with no name: ${b.outerHTML.slice(0, 160)}`; found.set(k, (found.get(k) || 0) + 1); }
  }
  for (const i of root.querySelectorAll("input, select, textarea")) {
    if (i.type === "hidden") continue;
    const lab = i.closest("label") || (i.id && root.querySelector(`label[for="${i.id}"]`));
    if (!lab && !i.getAttribute("aria-label") && !i.getAttribute("title") && !i.getAttribute("aria-labelledby")) {
      const k = `${tab}: field with no label: ${i.outerHTML.slice(0, 160)}`; found.set(k, (found.get(k) || 0) + 1);
    }
  }
  for (const img of root.querySelectorAll("svg")) {
    if (!img.getAttribute("aria-label") && !img.getAttribute("aria-hidden") && !img.getAttribute("role") && !img.querySelector("title")) {
      const k = `${tab}: svg with no label`; found.set(k, (found.get(k) || 0) + 1);
    }
  }
}
const scan = (where, root) => {
  for (const b of root.querySelectorAll("button, [role=button], a[href], ha-icon-button")) if (!name(b)) found.set(`${where}: button with no name: ${b.outerHTML.slice(0, 140)}`, 1);
  for (const i of root.querySelectorAll("input, select, textarea")) {
    if (i.type === "hidden") continue;
    const lab = i.closest("label") || (i.id && el.shadowRoot.querySelector(`label[for="${i.id}"]`));
    if (!lab && !i.getAttribute("aria-label") && !i.getAttribute("title") && !i.getAttribute("aria-labelledby")) found.set(`${where}: field with no label: ${i.outerHTML.slice(0, 140)}`, 1);
  }
};
let opened = 0;
for (const tab of ["overview", "plan", "schedules", "inverters", "meters", "ihd", "sockets", "insights", "settings", "diagnostics"]) {
  el.tab = tab; el._lastHtml = null; el._render(); await new Promise((r) => setTimeout(r, 30));
  const acts = [...new Set([...el.shadowRoot.querySelectorAll("#app [data-act]")].map((b) => b.dataset.act).filter((a) => /^(add|new|edit|open|scene|goal|appliance|sched|socket|meter|dev)/.test(a)))];
  for (const act of acts) {
    el.tab = tab; el._closeModal && el._modal && el._closeModal(); el._lastHtml = null; el._render(); await new Promise((r) => setTimeout(r, 20));
    const b = el.shadowRoot.querySelector(`#app [data-act="${act}"]`); if (!b) continue;
    b.dispatchEvent(new MouseEvent("click", { bubbles: true, composed: true }));
    await new Promise((r) => setTimeout(r, 120));
    const m = el.shadowRoot.getElementById("modal");
    if (m && m.innerHTML.trim()) { opened++; scan(`${tab} dialog ${act}`, m); }
  }
}
console.log("dialogs opened", opened);
for (const [k, n] of found) console.log(n, k);
console.log("done", found.size);
process.exit(0);
