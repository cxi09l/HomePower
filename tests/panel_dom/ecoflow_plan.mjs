// The EcoFlow app's schedules (#558). Plan tab: the battery's row on the 24-hour timeline (the app's tasks in place of
// HomePower's). Schedules tab: the offer to log in, the form (a refusal stays in it), a card for each task, changing a task (a refusal stays in the
// form), Refresh, errors, removal.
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
await import(`${PANEL}?v=ecoflow`); await customElements.get("homepower-panel").ready;
const el = document.createElement("homepower-panel"); document.body.appendChild(el);
const clone = (x) => JSON.parse(JSON.stringify(x));
const iso = (h) => new Date(Date.now() + h * 3600e3).toISOString();
const get = clone(payload.get), d0 = get.devices[0];
get.paused = false; get.settings = { ...get.settings, dry_run: false };
get.devices = [{ ...d0, name: "ES5000", control_enabled: false }];
const offer = { login: false, username: "", error: "", auth_failed: false, read_at: null, batteries: {}, others: [] };
const task = (index, kind, start, end, extra = {}) => ({ index, enabled: true, running: false, kind, days: [0, 1, 2, 3, 4, 5, 6], start, end,
  soc: kind === "charge" ? 100 : null, limit_w: kind === "charge" ? 1000 : null, home_w: 0, ...extra });
const tasks = [task(1, "charge", "00:00", "07:30", { limit_w: 900 }), task(2, "discharge", "07:30", "16:00"), task(4, "charge", "18:00", "24:00", { enabled: false, soc: 80, limit_w: null, days: [5, 6] })];
const bat = { key: d0.device_id, device_name: "STREAM 5000", family: "bkw", online: true, scheduled: true, custom: true, tasks, week: [{ days: [0, 1, 2, 3, 4, 5, 6], slots: [{ start: "00:00", end: "07:30", mode: "charge", power_w: 900, soc: 100 }, { start: "07:30", end: "16:00", mode: "discharge", power_w: 0, soc: null }] }],
  segments: [{ start: iso(-1), end: iso(8), mode: "discharge", power_w: 0, soc: null }, { start: iso(8), end: iso(15), mode: "charge", power_w: 900, soc: 100 }] };
const read = { ...offer, login: true, username: "me@example.com", read_at: iso(0), batteries: { [d0.device_id]: bat },
  others: [{ ...bat, key: "#1", device_name: "Cabin <b>", scheduled: false, custom: false, online: false, segments: [], tasks: [task(1, "discharge", "10:00", "11:00", { days: [], home_w: 500 }), task(2, "discharge", "12:00", "13:00", { days: [], once: "2026-12-19" })] }] };
get.live = { ...get.live, ecoflow_app: null, anker_app: null };
const sent = []; let refuse = null, answer = read;
el.hass = { states: {}, language: "en", connection: { subscribeMessage: () => Promise.resolve(() => {}) },
  callWS: async (m) => {
    sent.push(m);
    if (m.type === "homepower/get") return clone(get);
    if (m.type === "homepower/preview") return { conflicts: [], plan: [], prices: [], segments: { [d0.device_id]: [{ start: iso(2), end: iso(4), mode: "discharge", power_w: 500, source: "schedule Mine" }] } };
    if (m.type.startsWith("homepower/ecoflow_app/")) { if (refuse) throw new Error(refuse); return clone(answer); }
    return {};
  } };
await new Promise((r) => setTimeout(r, 200));
globalThis.confirm = w.confirm = () => true;
let alerted = ""; globalThis.alert = w.alert = (m) => { alerted = m; };
let failures = 0;
const check = (ok, what) => { console.log(ok ? "ok  " : "FAIL", what); if (!ok) failures++; };
const $ = (s) => el.shadowRoot.querySelector(s), $$ = (s) => [...el.shadowRoot.querySelectorAll(s)], text = () => el.shadowRoot.textContent;
const click = async (s) => { const b = $(s); if (!b) throw new Error("no " + s); b.click(); await new Promise((r) => setTimeout(r, 30)); };
const row = () => { const r = $$(".tl .row")[0]; return { html: r.innerHTML, titles: [...r.querySelectorAll(".seg2")].map((s) => s.title), title: r.title }; };
const set = (a) => { el.live = { ...el.live, ecoflow_app: clone(a) }; el._render(); };

const tab = (t) => { $(`[data-tab="${t}"]`).click(); return new Promise((r) => setTimeout(r, 30)); };
get.schedules = el.data.schedules = [];
await tab("schedules");
check(!/EcoFlow app/.test(text()), "no EcoFlow battery: nothing is offered");
set(offer);
check(/Add your EcoFlow app login/.test(text()) && !$('[data-act="eco-refresh"]'), "an EcoFlow battery and no login: offered");

// ---- the login form
await click('[data-act="eco-login"]');
check($("#eco-pass").type === "password" && !$('[data-act="eco-remove"]'), "the form: a hidden password");
await click('[data-act="eco-save"]');
check(/Enter the email address/.test($("#m-err").textContent) && !sent.some((m) => m.type === "homepower/ecoflow_app/save"), "an email address is needed");
$("#eco-user").value = " me@example.com "; $("#eco-pass").value = " s p ";
refuse = "EcoFlow did not accept the login (wrong password)";
await click('[data-act="eco-save"]');
check($("#m-err").textContent === refuse && !!$("#eco-user"), "refused: said in the form, which stays open");
refuse = null;
await click('[data-act="eco-save"]');
const save = sent.filter((m) => m.type === "homepower/ecoflow_app/save").pop();
check(save.username === "me@example.com" && save.password === " s p " && !$("#eco-user"), "saved as typed; the form closes");

// ---- shown
await tab("plan");
const r = row();
check(/Discharge.*Charge.*max 900 W/.test($$('.tl .row')[0].textContent) && !$('[data-act^="eco-"]'), "the limit is on the bar");
check(!/Mine/.test(r.html) && r.titles.length === 2 && r.titles[1] === "EcoFlow app: Charge, up to 100%, up to 900 W from the grid" && r.titles[0] === "EcoFlow app: Discharge to the home", "the app's tasks in place of HomePower's");
check(/schedule set in the EcoFlow app/.test(r.title), "monitor only: the row says the app's schedule is followed");
const words = $$("details").find((x) => x.querySelector("summary").textContent === "In words");
check((words.textContent.match(/set in the EcoFlow app/g) || []).length === 2, "in words: the app's tasks");

// ---- the Schedules tab: today's timeline and every task
await tab("schedules");
check($('[data-act="eco-refresh"]').textContent.trim() === "Refresh EcoFlow" && !/No schedules yet/.test(text()), "the buttons name the maker");
check(row().titles.join() === "EcoFlow app: Charge, up to 100%, up to 900 W from the grid,EcoFlow app: Discharge to the home" && /max 900 W/.test($$(".tl .row")[0].textContent), "today's timeline has the app's tasks");
check(/19 Dec|Dec 19/.test(text()) && $$(".card.sch").length === 5 && $$(".card.sch.off").length === 1, "a card for each task, one switched off faded");
check(/00:00 – 07:30/.test(text()) && $$(".card.sch")[2].querySelectorAll(".dayrow .on").length === 2 && /Off/.test(text()), "the task list: times, days, off");
check(/Cabin <b>/.test(text()) && /not in its scheduled mode/.test(text()) && /\(offline\)/.test(text()) && /Some dates/.test(text()) && /Discharge\s+On · at 500 W/.test(text()), "a battery not in HomePower, offline, not scheduled");
check($('[data-act="eco-edit"][data-key="#1"]').disabled && !$(`[data-act="eco-edit"][data-key="${d0.device_id}"]`).disabled, "an offline battery's tasks cannot be changed");

// ---- a task changed
await click(`[data-act="eco-edit"][data-key="${d0.device_id}"][data-index="4"]`);
check(!$("#eco-on").checked && $("#eco-start").value === "18:00" && $("#eco-end").value === "00:00" && $("#eco-soc").value === "80" && $("#eco-limit").value === "0", "the task's form: as the battery has it (24:00 as 00:00)");
$("#eco-on").checked = true; $("#eco-end").value = "21:30"; $("#eco-limit").value = "1100.4";
refuse = "it would overlap task 2 (16:00–23:30): tasks must not overlap";
await click('[data-act="eco-task-save"]');
check($("#m-err").textContent === refuse && !!$("#eco-on"), "an overlap refused: said in the form, which stays open");
refuse = null;
await click('[data-act="eco-task-save"]');
const t = sent.filter((m) => m.type === "homepower/ecoflow_app/task").pop();
check(t.key === d0.device_id && t.index === 4 && t.enabled === true && t.start === "18:00" && t.end === "21:30" && t.soc === 80 && t.limit_w === 1100 && !$("#eco-on"), "sent as set; the form closes");
await click(`[data-act="eco-edit"][data-key="${d0.device_id}"][data-index="2"]`);
check(!$("#eco-soc") && !$("#eco-limit"), "a discharge has no level or limit to set");
await click('[data-act="eco-task-save"]');
const t2 = sent.filter((m) => m.type === "homepower/ecoflow_app/task").pop();
check(t2.index === 2 && t2.soc === null && t2.limit_w === null, "a discharge: no level or limit sent");
el._ecoTaskModal("#1", 2);
check(/19 Dec|Dec 19/.test($(".modal .lead").textContent) && !/Some dates/.test($(".modal .lead").textContent), "a one-off task's form names its date (#564)");
el._closeModal(); el._ecoTaskModal("#1", 1);
check(/Some dates/.test($(".modal .lead").textContent), "a task on neither weekdays nor a date: 'some dates'");
el._closeModal(); el._ecoTaskModal("nope", 1); el._ecoTaskModal(d0.device_id, 99);
check(!$("#eco-on"), "a task no longer there: no form");

// ---- Refresh
const was = el.live;
el.live = { ...was, ecoflow_app: { ...read, batteries: { [d0.device_id]: { ...bat, mode: "scheduled" } }, others: [{ ...bat, key: "#1", scheduled: false, custom: false, mode: "ai" }] } }; el._render();
check(/Mode in the app: Scheduled\./.test(text()) && /in AI mode, so these tasks are not in use/.test(text()) && !/not in its scheduled mode/.test(text()), "the mode the app has the battery in is named");
el.live = was; el._render();
answer = { ...read, batteries: { [d0.device_id]: { ...bat, scheduled: false, custom: false, segments: [], tasks: [] } }, others: [] };
$('[data-act="eco-refresh"]').click();
check($('[data-act="eco-refresh"]').disabled, "Refresh: busy while it reads");
await new Promise((r) => setTimeout(r, 30));
check(/No tasks are set/.test(text()), "Refresh: what is read now is shown");
await tab("plan"); check(/Mine/.test(row().html), "no tasks in use: HomePower's plan"); await tab("schedules");
refuse = "no EcoFlow app login is kept";
await click('[data-act="eco-refresh"]');
check(alerted === refuse, "a failed Refresh says why");
refuse = null;

// ---- tasks set to overlap in the app: warned of only with Settings > EcoFlow's switch on (#638)
const over = { ...read, batteries: { [d0.device_id]: { ...bat, clashes: [[1, 2]] } } };
set(over);
check(!/overlap/.test(text()), "overlapping tasks: no warning with the setting off (the default)");
el.data.settings = { ...el.data.settings, eco_overlap_warn: true }; set(over);
check($$(".banner.warn").some((b) => /ES5000: the tasks 00:00–07:30 and 07:30–16:00 overlap/.test(b.textContent)), "overlapping tasks: warned of, naming both");
set(read);
check(!/overlap\. The battery/.test(text()), "none overlap: no warning");
el.data.settings = { ...el.data.settings, eco_overlap_warn: false };
// ---- waiting, nothing found, an error
set({ ...read, read_at: null, batteries: {}, others: [] });
check(/Loading/.test(text()), "not read yet: loading");
set({ ...read, batteries: {}, others: [] });
check(/No schedule was read from an EcoFlow battery/.test(text()), "nothing found: said");
set({ ...read, error: "no <answer>", auth_failed: true });
check(/no <answer>. Showing what was read/.test(text()) && $('[data-act="eco-refresh"]').disabled, "a refused login: said, the last read kept, Refresh waits for a new one");

// ---- removed
await click('[data-act="eco-login"]');
check($("#eco-user").value === "me@example.com" && $("#eco-pass").placeholder === "unchanged", "editing: the password kept unless typed");
globalThis.confirm = w.confirm = () => false;
await click('[data-act="eco-remove"]');
check(!sent.some((m) => m.type === "homepower/ecoflow_app/remove"), "removal is asked about first");
globalThis.confirm = w.confirm = () => true; answer = offer;
await click('[data-act="eco-remove"]');
check(sent.some((m) => m.type === "homepower/ecoflow_app/remove") && !$("#eco-user") && /Add your EcoFlow app login/.test(text()), "removed: offered again");
process.exit(failures ? 1 : 0);
