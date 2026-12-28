"use strict";

/* A very small stand-in for a browser, for test_pages.py: node browser.js WEB PAGE.
   It has a clock of its own, so minutes take no time. It runs a scene for the page and
   writes down when the page has asked the Raspberry Pi for something, as JSON. */

const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
const [, , web, page] = process.argv;

/* ---------- the clock ---------- */
let now = 1e12, timers = [], number = 0;
const later = (work, wait, again) => { timers.push({ id: number += 1, at: now + wait, work, again: again ? wait : 0 }); return number; };
const stop = (id) => { timers = timers.filter((timer) => timer.id !== id); };
const settle = async () => { for (let turn = 0; turn < 50; turn += 1) await Promise.resolve(); };
async function pass(seconds) {
  const end = now + seconds * 1000;
  for (;;) {
    const next = timers.filter((timer) => timer.at <= end).sort((a, b) => a.at - b.at)[0];
    if (!next) break;
    now = Math.max(now, next.at);
    if (next.again) next.at += next.again; else stop(next.id);
    next.work();
    await settle();
  }
  now = end;
}

/* ---------- the page ---------- */
const parts = {}, listeners = [], clicked = [];
function part(id = "") {
  const its = { id, hidden: false, textContent: "", className: "", value: "", children: [], disabled: false };
  its.replaceChildren = (...children) => { its.children = children; };
  its.append = (...children) => { its.children.push(...children); };
  its.prepend = (...children) => { its.children.unshift(...children); };
  its.querySelector = () => part();
  its.querySelectorAll = () => [];
  const classes = new Set();
  its.classList = { add: (name) => classes.add(name), remove: (...names) => { for (const name of names) classes.delete(name); }, contains: (name) => classes.has(name), toggle: (name, on = !classes.has(name)) => { if (on) classes.add(name); else classes.delete(name); return on; } };
  its.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1600, height: 900 });
  its.setPointerCapture = () => {};
  its.style = {};
  its.events = {};
  its.addEventListener = (what, work) => { its.events[what] = work; };
  its.setAttribute = its.removeAttribute = its.load = its.blur = () => {};
  its.play = async () => {};
  its.focus = () => {};
  its.click = () => clicked.push(its);
  its.previousElementSibling = {};
  return its;
}
const html = fs.readFileSync(path.join(web, `${page}.html`), "utf8");
const sections = [...html.matchAll(/<section id="(\w+)"/g)].map((found) => found[1]);
for (const [, , id, more] of html.matchAll(/<(\w+)[^>]*?\sid="([\w-]+)"([^>]*)>/g)) parts[id] = Object.assign(part(id), { hidden: /\shidden/.test(more) });
const document = {
  hidden: false, createElement: () => part(), getElementById: (id) => parts[id] || null, querySelector: () => part(),
  querySelectorAll: (which) => (which === "main > section" ? sections.map((id) => parts[id]) : []),
  addEventListener: (what, work) => { if (what === "visibilitychange") listeners.push(work); }, body: part(), activeElement: null,
};
const see = async (seen) => { document.hidden = !seen; for (const work of listeners) work(); await settle(); };

/* ---------- the Raspberry Pi ---------- */
const pi = { nacl: null, asked: [], state: null, controllers: 0, away: false };
const answer = (value) => ({ ok: true, status: 200, json: async () => value });
const text = (bytes) => Buffer.from(bytes).toString("base64");
async function fetch(address, options = {}) {
  const asked = { at: Math.round((now - 1e12) / 100) / 10, address };
  pi.asked.push(asked);
  if (pi.away) throw new TypeError("Failed to fetch");
  if (address === "/api/apps") return answer({ apps: [], starting: "", network: true, bluetooth: true, store: false, storage: true, room: "" });
  if (address === "/api/hello") return answer({ key: text(shared), shown: false, on: true, app: "", hands: true, controllers: pi.controllers });
  if (address.startsWith("/live.mp4")) return film(asked, options.signal);
  if (address !== "/api/do") return answer({});
  const bytes = Buffer.from(JSON.parse(options.body).sealed, "base64"), box = pi.nacl.box;
  const message = JSON.parse(Buffer.from(box.open.after(new Uint8Array(bytes.subarray(24)), new Uint8Array(bytes.subarray(0, 24)), shared)).toString());
  Object.assign(asked, { what: message.do, with: message.with });
  const nonce = new Uint8Array(24);
  const sealed = box.after(new Uint8Array(Buffer.from(JSON.stringify({ to: message.count, value: { value: pi.state } }))), nonce, shared);
  return answer({ sealed: text(Buffer.concat([nonce, sealed])) });
}

/** A video that never ends: ten pieces in a second, always two together, until the page has enough. ``asked.end`` is when that was. */
function film(asked, signal) {
  signal.onabort = () => { asked.end = Math.round((now - 1e12) / 100) / 10; };
  let count = 0;
  const read = () => new Promise((done, failed) => { if (signal.aborted) failed(new Error("aborted")); else later(() => done({ done: false, value: new Uint8Array(9) }), (count += 1) % 2 ? 200 : 0, false); });
  return { ok: true, headers: { get: () => "video/mp4" }, body: { getReader: () => ({ read }) } };
}
class MediaSource {
  static isTypeSupported() { return true; }
  addEventListener(what, work) { later(work, 1, false); }
  addSourceBuffer() { const its = part(); its.appendBuffer = its.remove = () => { if (its.updating) throw new Error("one thing after the other"); its.updating = true; later(() => { its.updating = false; its.events.updateend(); }, 1, false); }; return its; }
}

const shared = new Uint8Array(32).fill(7);
const kept = { network: JSON.stringify({ session: "s", count: 0, shared: text(shared) }) };
const everywhere = {}, pads = [];
const steps = [null];           // of the button for "back"
const history = {
  replaceState() {}, pushState(state) { steps.push(state); }, back() { history.go(-1); },
  go(way) { steps.splice(steps.length + way); later(() => everywhere.popstate({ state: steps.at(-1) }), 1, false); },
};
class Clock extends Date { static now() { return now; } }
const world = vm.createContext({
  document, fetch, crypto, TextEncoder, TextDecoder, Uint8Array, btoa, atob, console: { ...console, info: console.error }, Date: Clock, Image: function () { return part(); },
  setTimeout: (work, wait) => later(work, wait, false), setInterval: (work, wait) => later(work, wait, true), clearTimeout: stop, clearInterval: stop,
  sessionStorage: { getItem: (name) => kept[name] ?? null, setItem() {}, removeItem() {} }, location: { replace() {}, reload() {}, hash: "", pathname: "/" }, history, scrollTo() {}, addEventListener: (what, work) => { everywhere[what] = work; },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, navigator: { userAgent: "", getGamepads: () => pads }, requestAnimationFrame: (work) => later(work, 16, false), AbortController, MediaSource, matchMedia: () => ({ matches: false, addEventListener() {} }), URL: { createObjectURL: () => "", revokeObjectURL() {} },
});
world.self = world;

/* ---------- what somebody does ---------- */
const DEVICE = { id: "AA", name: "Pad", kind: "Controller", paired: false, connected: false, battery: null };
const calm = { busy: "", note: "", good: true, question: "", typing: "", devices: [DEVICE] };
const FOLDER = { path: "Games", looking: false, gone: false, size: 14e6, more: 0, items: [
  { name: "Old", label: "Old", size: 9e6, files: 7, folder: true, mark: "AAAAAAAA" }, { name: "big.nes", label: "big.nes", size: 5e6, files: 1, folder: false, mark: "BBBBBBBB" }] };
const click = async (id) => { parts[id].onclick(); await settle(); };
const scenes = {
  async index() { await pass(10); await see(false); await pass(600); await see(true); },
  async network() { await pass(10); await see(false); await pass(600); await see(true); await pass(10); },
  async store() { await pass(10); await see(false); await pass(600); await see(true); await pass(10); },
  async files() {
    await pass(10);
    await see(false);
    await pass(600);
    await see(true);
    await pass(10);
    const note = (what) => said.push([what, steps.length, sections.find((id) => !parts[id].hidden), parts.path.children.map((one) => one.textContent).join(" > ")]);
    const back = async (press) => { press(); await pass(0.1); };
    const press = async (one) => { one.onclick(); await settle(); };
    await press(parts["folder-list"].children[0]);
    note("Music");
    await press(parts.list.children[0]);
    note("Album");
    await press(parts["folder-delete"]);
    note("a question");
    await back(history.back);
    note("the answer is no");
    pi.away = true;
    await back(history.back);
    pi.away = false;
    note("no connection");
    await pass(6);
    await back(parts.path.children[0].onclick);
    note("all of them at once");
    await press(parts["folder-list"].children[0]);
    await press(parts.list.children[0]);
    await back(history.back);
    note("one back");
    pi.state = { ...pi.state, files: [{ name: "One.mp3", size: 5e6 }] };
    await pass(6);
    await press(parts.list.children.at(-1));
    note("a file");
    pi.state = { ...pi.state, id: "g", name: "One.mp3", size: 5e6, address: "/get/g", g: { state: "goes", have: 1e6 } };
    await press(parts["one-get"]);
    await pass(1.1);
    said.push(clicked.map((link) => `${link.href} ${link.download}`).join(), parts.getting.children.length, parts.getting.children[0].children[2].textContent);
    pi.state = { ...pi.state, g: { state: "done", have: 5e6 } };
    await pass(1.1);
    said.push(parts.getting.children.length, parts["result-text"].textContent);
    await press(parts["one-rename"]);
    note("a new name");
    said.push(parts["sure-field"].value, parts["sure-text"].textContent);
    parts["sure-field"].value = "Two";
    parts["sure-form"].onsubmit({ preventDefault() {} });
    await settle();
    await pass(0.1);
    note("renamed");
    await press(parts.list.children.at(-1));
    await press(parts["one-delete"]);
    await back(history.back);
    note("not deleted");
    pi.state = { ...pi.state, files: [] };
    await pass(6);
    note("somebody else has deleted it");
    await back(parts["folder-back"].onclick);
    note("and one more");
  },
  async storage() {
    await pass(10);
    await see(false);
    await pass(600);
    await see(true);
    await pass(10);
    const rows = parts.things.children;
    said.push(rows.map((row) => row.children[1].textContent).join(), parts.clean.textContent, parts.clean.hidden);
    await rows[0].onclick();                    // the folder with games
    await settle();
    said.push(parts.folder.hidden, parts.items.children.length, parts["folder-facts"].textContent);
    pi.state = { ...pi.state, folder: FOLDER };
    await pass(2);
    said.push(parts.items.children.length, parts["folder-facts"].textContent, parts.delete.hidden);
    const tick = parts.items.children[1].children[0];
    tick.checked = true;
    await tick.onchange();
    said.push(parts.delete.hidden, parts.delete.textContent);
    await click("delete");
    said.push(parts.sure.hidden, parts["sure-names"].children.map((one) => one.textContent).join(), parts["sure-text"].textContent, pi.asked.some((asked) => asked.what === "erase"));
    await click("sure-go");
    await click("up");
    await parts.things.children[2].onclick();   // the app
    await settle();
    await click("clear");
    await click("clean-go");
  },
  async watch() {
    const key = async (what, name) => { everywhere[what]({ key: name, code: name, target: { closest: () => null }, preventDefault() {} }); await settle(); };
    parts.screen.buffered = { length: 1, start: () => 0, end: () => (now - 1e12) / 1000 };
    Object.assign(parts.screen, { currentTime: 0, readyState: 4 });
    await pass(1);
    parts.screen.currentTime = 0.99;
    await pass(4);
    said.push(parts.look.hidden, parts.pad.hidden, parts.say.textContent, Math.round(parts.screen.currentTime * 10) / 10);
    await key("keydown", "ArrowRight");
    await key("keydown", "Enter");
    await pass(1);
    await key("keyup", "Enter");
    await pass(1);
    everywhere.blur();
    await pass(5);
    await see(false);
    await pass(600);
    await see(true);
    await pass(60);
    await key("keydown", "x");      // a tap between two steps of the network
    await key("keyup", "x");
    await pass(1);
    const finger = async (what, x, y) => { parts.screen.events[what]({ pointerId: 5, clientX: x, clientY: y, button: 0, preventDefault() {} }); await settle(); };
    await finger("pointerdown", 400, 450);
    for (let step = 1; step <= 10; step += 1) { await finger("pointermove", 400 + step * 80, 450); await pass(0.01); }
    await finger("pointerup", 1200, 450);
    await pass(1);
    said.push(parts.pad.hidden);
    pi.controllers = 1;
    await pass(3);
    said.push(parts.pad.hidden, parts.spare.hidden);
    pi.controllers = 0;
    await pass(3);
    said.push(parts.pad.hidden);
    pads.push({ connected: true, mapping: "standard", buttons: [{ value: 1 }], axes: [0.5, 0, 0, 0] });
    everywhere.gamepadconnected();
    await pass(1);
    said.push(parts.pad.hidden);
    pads.pop();
    await pass(1);
    said.push(parts.pad.hidden);
  },
  async sound() {
    await pass(10);
    await see(false);
    await pass(600);
    await see(true);
    await pass(10);
    const rows = () => parts.outputs.children.map((row) => row.children.map((one) => one.textContent).join(":"));
    said.push(rows().join(), parts.say.textContent, parts.much.textContent, parts.where.hidden);
    pi.state = { ...pi.state, chosen: "j", on: "Audio jack" };
    await parts.outputs.children[2].onclick();
    await settle();
    said.push(rows().join(), parts.say.textContent);
    pi.state = { ...pi.state, line: "This display takes no sound. Choose another output", level: 0 };
    parts.level.value = 30;
    parts.level.oninput();
    said.push(parts.much.textContent);
    await pass(3);
    said.push(parts.say.textContent, parts.much.textContent);
    await click("test");
  },
  async bluetooth() {
    await pass(9);
    await click("find");
    await pass(21);
    await see(false);
    await pass(30);
    await see(true);
    await pass(200);
    pi.state = { ...calm, busy: "Pairing Pad" };
    await parts.found.children[0].onclick();
    await click("find");
    await pass(5);
    pi.state = { ...calm, note: "Pad is connected.", devices: [{ ...DEVICE, paired: true, connected: true, battery: 80 }] };
    await pass(5);
    said.push(parts.say.textContent, parts.find.textContent, parts.paired.children.length, parts.found.children.length);
    await parts.paired.children[0].onclick();
    await click("forget");
    said.push(pi.asked.filter((asked) => asked.what === "unpair").length, parts.sure.hidden);
    pi.state = { ...calm, devices: pi.state.devices };
    await click("sure-go");
    said.push(parts.say.textContent, parts.near.hidden);
    await pass(40);
    said.push(parts.say.textContent);
    const star = { ...DEVICE, id: "EE", name: "Evening Star", kind: "Speaker or headphones", paired: true, connected: true };
    pi.state = { ...calm, devices: [star, { ...DEVICE, id: "XX", name: "Star", kind: "" }, { ...DEVICE, id: "YY", name: "Lamp", kind: "", other: true }] };
    await click("find");
    await pass(2);
    said.push(parts.found.children.length, parts["more-title"].textContent, parts.more.hidden, parts["look-note"].textContent.includes("stutter"));
    pi.state = { ...pi.state, quiet: true };
    await pass(2);
    said.push(parts.find.textContent);
    await parts.paired.children[0].onclick();
    said.push(parts.test.hidden);
    await click("test");
  },
};
const said = [];
pi.state = {
  bluetooth: calm, watch: { ticket: "t", known: false }, files: { folders: [{ path: "Music", title: "Music", types: [], about: "", count: 1 }], files: [], waiting: [], more: 0, room: 5e9, app: "", piece: 8e6, share: null }, store: { doing: "", share: -1, last: "", good: true, looking: false, lacking: 0, apps: [] },
  storage: { total: 117e9, free: 95e9, parts: [1e9, 17e9, 3e9, 1e9, 95e9], known: true, busy: "", note: "", good: true, other: [], spare: 1e9, missing: "", shop: true, folder: null, waste: [{ words: "Old logs", size: 1e9, can: true }],
    things: [{ kind: "folder", id: "Games", name: "Games", size: 17e9, files: 8, code: 0, data: 0, cache: 0 }, { kind: "app", id: "arcade", name: "Arcade", size: 1e9, files: 0, code: 7e8, data: 2e8, cache: 1e8 }] },
  sound: { there: true, level: 40, line: "", on: "TV or monitor (HDMI)", chosen: "", outputs: [{ node: "h", name: "TV or monitor (HDMI)" }, { node: "j", name: "Audio jack" }] },
  network: { busy: "", note: "", limit: "", good: true, radios: 1, canLook: true, cable: "", cableAddress: "", wifi: "", wifiAddress: "", hotspot: true, name: "Pi", how: "always", here: "hotspot", places: [] },
}[page];
if (page === "storage") {
  parts.bar.children = [0, 1, 2, 3, 4].map(() => part());
  parts.parts.querySelectorAll = () => parts.bar.children;
}
(async () => {
  for (const [, script] of html.matchAll(/<script src="\/(\w+\.js)">/g)) {
    vm.runInContext(fs.readFileSync(path.join(web, script), "utf8"), world, { filename: script });
    if (script === "nacl.js") pi.nacl = vm.runInContext("nacl", world);
  }
  await settle();
  await scenes[page]();
  console.log(JSON.stringify({ asked: pi.asked, said }));
})().catch((error) => { console.error(error); process.exit(1); });
