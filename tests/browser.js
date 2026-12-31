"use strict";

/* A very small stand-in for a browser, for test_pages.py: node browser.js WEB PAGE [SCENE] [NEWS].
   It has a clock of its own, so minutes take no time. It runs a scene for the page and
   writes down when the page has asked the Raspberry Pi for something, as JSON. */

const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
const [, , web, page, scene = page, news = "{}"] = process.argv;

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
  const its = { id, hidden: false, textContent: "", className: "", value: "", children: [], disabled: false, dataset: {}, above: null };
  const own = (children) => { for (const child of children) if (child && typeof child === "object") child.above = its; return children; };
  its.replaceChildren = (...children) => { its.children = own(children); };
  its.append = (...children) => { its.children.push(...own(children)); };
  its.prepend = (...children) => { its.children.unshift(...own(children)); };
  its.remove = () => { if (its.above) its.above.children = its.above.children.filter((one) => one !== its); its.above = null; };
  its.querySelector = () => part();
  its.querySelectorAll = () => [];
  its.closest = (which) => { for (let one = its; one; one = one.above) if (which.startsWith(".") && one.className.split(" ").includes(which.slice(1))) return one; return null; };
  const classes = new Set();
  its.classList = { add: (name) => classes.add(name), remove: (...names) => { for (const name of names) classes.delete(name); }, contains: (name) => classes.has(name) || its.className.split(" ").includes(name), toggle: (name, on = !classes.has(name)) => { if (on) classes.add(name); else classes.delete(name); return on; } };
  its.getBoundingClientRect = () => its.box || { left: 0, top: 0, width: 1600, height: 900 };
  its.setPointerCapture = its.setSelectionRange = () => {};
  its.showModal = () => { its.open = true; };
  its.close = () => { its.open = false; };
  its.style = { setProperty: (name, value) => { its.style[name] = value; }, removeProperty: (name) => { delete its.style[name]; } };
  its.events = {};
  its.addEventListener = (what, work, options) => { const before = options?.once ? null : its.events[what]; its.events[what] = before ? (event) => { before(event); work(event); } : work; };
  its.setAttribute = its.removeAttribute = its.load = its.blur = () => {};
  its.play = async () => {};
  its.focus = () => {};
  its.click = () => clicked.push(its);
  its.previousElementSibling = {};
  its.buffered = { length: 0 };
  Object.defineProperty(its, "firstChild", { get: () => its.children[0] });
  return its;
}
const html = fs.readFileSync(path.join(web, `${page}.html`), "utf8");
const sections = [...html.matchAll(/<section id="(\w+)"/g)].map((found) => found[1]);
for (const [, , id, more] of html.matchAll(/<(\w+)[^>]*?\sid="([\w-]+)"([^>]*)>/g)) parts[id] = Object.assign(part(id), { hidden: /\shidden/.test(more) });
const above = {};         // what the whole page hears before any part of it
const document = {
  hidden: false, createElement: () => part(), createElementNS: () => part(), documentElement: part(), getElementById: (id) => parts[id] || null, querySelector: (which) => (which.startsWith("dialog") ? null : part()),
  querySelectorAll: (which) => (which === "main > section" ? sections.map((id) => parts[id]) : []),
  addEventListener: (what, work) => { if (what === "visibilitychange") listeners.push(work); else above[what] = work; }, body: part(), activeElement: null,
};
const see = async (seen) => { document.hidden = !seen; for (const work of listeners) work(); await settle(); };

/* ---------- the Raspberry Pi ---------- */
const pi = { nacl: null, asked: [], state: null, news: JSON.parse(news), replies: {}, known: true, away: false, answer: { left: 60, alone: true, others: false } };
/** The Raspberry Pi tells by itself what changes. */
class EventSource { constructor() { pi.line = this; } }
const tell = async (fresh) => { Object.assign(pi.news, fresh); pi.line.onmessage({ data: JSON.stringify(pi.news) }); await settle(); };
const answer = (value) => ({ ok: true, status: 200, json: async () => value });
const text = (bytes) => Buffer.from(bytes).toString("base64");
async function fetch(address, options = {}) {
  const asked = { at: Math.round((now - 1e12) / 100) / 10, address };
  pi.asked.push(asked);
  if (pi.away) throw new TypeError("Failed to fetch");
  if (address === "/api/apps") return answer({ apps: [], starting: "", network: true, bluetooth: true, store: false, storage: true, room: "" });
  if (address === "/api/hello") return answer({ key: text(shared), shown: false, on: true, app: "", hands: true, ...pi.news });
  if (address === "/api/ask") return answer(pi.answer);
  if (address.startsWith("/live.mp4")) return film(asked, options.signal);
  if (address !== "/api/do") return answer({});
  const bytes = Buffer.from(JSON.parse(options.body).sealed, "base64"), box = pi.nacl.box;
  const message = JSON.parse(Buffer.from(box.open.after(new Uint8Array(bytes.subarray(24)), new Uint8Array(bytes.subarray(0, 24)), shared)).toString());
  Object.assign(asked, { what: message.do, with: message.with });
  const nonce = new Uint8Array(24);
  const sealed = box.after(new Uint8Array(Buffer.from(JSON.stringify({ to: message.count, value: { value: pi.replies[message.do] ?? pi.state } }))), nonce, shared);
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
const kept = scene === "enter" ? {} : { network: JSON.stringify({ session: "s", count: 0, shared: text(shared) }) };
const everywhere = {}, pads = [], stored = {}, sideways = { matches: false, addEventListener: (_, work) => { sideways.turn = work; } };
const steps = [null];           // of the button for "back"
const history = {
  replaceState() {}, pushState(state) { steps.push(state); }, back() { history.go(-1); },
  go(way) { steps.splice(steps.length + way); later(() => everywhere.popstate({ state: steps.at(-1) }), 1, false); },
};
class Clock extends Date { static now() { return now; } }
const world = vm.createContext({
  document, fetch, crypto, TextEncoder, TextDecoder, Uint8Array, btoa, atob, console: { ...console, info: console.error }, Date: Clock, Image: function () { return part(); },
  setTimeout: (work, wait) => later(work, wait, false), setInterval: (work, wait) => later(work, wait, true), clearTimeout: stop, clearInterval: stop,
  sessionStorage: { getItem: (name) => kept[name] ?? null, setItem() {}, removeItem() {} }, location: { replace() {}, reload() {}, hash: "", pathname: "/", hostname: "pi", origin: "http://pi:8082" }, history, scrollTo() {}, addEventListener: (what, work) => { everywhere[what] = work; },
  localStorage: { getItem: (name) => stored[name] ?? null, setItem(name, value) { stored[name] = String(value); }, removeItem(name) { delete stored[name]; } }, navigator: { userAgent: "", getGamepads: () => pads }, requestAnimationFrame: (work) => later(work, 16, false), AbortController, MediaSource, EventSource, matchMedia: (which) => (which.includes("landscape") ? sideways : { matches: false, addEventListener() {} }), URL: { createObjectURL: () => "", revokeObjectURL() {} },
});
world.self = world;

/* ---------- what somebody does ---------- */
const DEVICE = { id: "AA", name: "Pad", kind: "Controller", paired: false, connected: false, battery: null };
const calm = { busy: "", note: "", good: true, question: "", typing: "", devices: [DEVICE] };
const FOLDER = { path: "Games", looking: false, gone: false, size: 14e6, more: 0, items: [
  { name: "Old", label: "Old", size: 9e6, files: 7, folder: true, mark: "AAAAAAAA" }, { name: "big.nes", label: "big.nes", size: 5e6, files: 1, folder: false, mark: "BBBBBBBB" }] };
const key = async (what, name) => { everywhere[what]({ key: name, code: name, target: { closest: () => null }, preventDefault() {} }); await settle(); };
const touch = async (part, what, x, y, id = 5, target = part) => { part.events[what]?.({ pointerId: id, pointerType: "touch", clientX: x, clientY: y, button: 0, target, preventDefault() {} }); await settle(); };
const click = async (id) => { parts[id].onclick(); await settle(); };

/** Numbers from 0 to 1 that are the same in each run. */
const lots = (seed) => () => { seed = seed * 16807 % 2147483647; return seed / 2147483647; };

/** Video at 30 pictures a second, over a network where each one is up to ``late`` seconds late, and that stops now and then: [when, for how long].
    ``seen``: how far behind the newest picture the player is, for each second. ``dry``: when it had nothing left. */
async function playing(seconds, late, stops) {
  const { follow, distance } = vm.runInContext("({ follow, distance })", world), video = parts.screen, buffer = part(), chance = lots(7), begun = now, waits = [], seen = [], dry = [];
  let sent = 0, end = 0, ready = 0, stalled = true;
  distance.least = 0.07;
  distance.begin(0.1, now);
  Object.assign(video, { readyState: 4, currentTime: 0, playbackRate: 1, buffered: { length: 1, start: () => Math.max(0, end - 5), end: () => end } });
  for (let tick = 0; tick < seconds * 1000; tick += 1) {
    const at = tick / 1000;
    now = begun + tick;
    while (sent / 30 <= at) {
      const stop = stops.find(([from, long]) => at >= from && at < from + long);
      ready = Math.max(ready, stop ? stop[0] + stop[1] : 0, at + chance() * late(at));
      waits.push(ready);
      sent += 1;
    }
    while (waits.length && waits[0] <= at) { waits.shift(); end += 1 / 30; if (end > 0.05) stalled = false; await follow(buffer); }
    if (!stalled) video.currentTime += 0.001 * video.playbackRate;
    if (!stalled && video.currentTime >= end) { video.currentTime = end; stalled = true; dry.push(at); video.events.waiting(); }
    if (tick % 1000 === 999) seen.push(Math.round((end - video.currentTime) * 100) / 100);
  }
  return { seen, dry };
}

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
    await parts["app-costly"].children[0].onclick();
    await settle();
    said.push(parts.sure.hidden, parts["sure-title"].textContent, parts["sure-text"].textContent, pi.asked.some((asked) => asked.what === "drop"));
    await click("sure-no");
    said.push(parts.app.hidden);
    await parts["app-costly"].children[0].onclick();
    await click("sure-go");
    await click("clean-go");
  },
  /* A phone, or a computer once it presses a key. What it shows is written down as [picture, buttons, line]. */
  async watch() {
    const shows = () => said.push([!parts.look.hidden, !parts.pad.hidden, parts.line.textContent]);
    parts.screen.buffered = { length: 1, start: () => 0, end: () => (now - 1e12) / 1000 };
    Object.assign(parts.screen, { currentTime: 0, readyState: 4 });
    await pass(1);
    parts.screen.currentTime = 0.99;
    await pass(4);
    shows();
    said.push(parts.say.textContent, Math.round(parts.screen.currentTime * 10) / 10);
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
    shows();
    await touch(parts.screen, "pointerdown", 400, 450);
    for (let step = 1; step <= 10; step += 1) { await touch(parts.screen, "pointermove", 400 + step * 80, 450); await pass(0.01); }
    await touch(parts.screen, "pointerup", 1200, 450);
    await pass(1);
    shows();
    await tell({ real: ["controller"] });
    shows();
    await pass(3);
    await tell({ real: [] });
    shows();
    await pass(3);
    pads.push({ connected: true, mapping: "standard", buttons: [{ value: 1 }, { value: 0 }, { value: 0 }, { value: 0 }], axes: [0.5, 0, 0, 0] });
    everywhere.gamepadconnected();
    await pass(1);
    shows();
    pads.pop();
    await pass(1);
    shows();
  },
  /* Everything that can be there instead of the buttons, and a touch that brings them back. */
  async around() {
    await pass(1);
    for (const one of ["controller", "keyboard", "mouse", "touch", "remote"]) {
      await tell({ real: [one] });
      const gone = parts.pad.hidden, words = parts.line.textContent;
      await touch(parts.screen, "pointerdown", 400, 450);
      await touch(parts.screen, "pointerup", 400, 450);
      const back = !parts.pad.hidden;
      await pass(30);
      const stays = !parts.pad.hidden;
      await tell({ app: pi.news.app });
      await tell({ real: [one, "mouse2"] });
      const again = parts.pad.hidden;
      await tell({ real: [] });
      said.push([one, gone, words, back, stays, again, !parts.pad.hidden]);
    }
  },
  /* Fingers on the buttons. The stand-in has no layout, so each button gets a place here, in a row. */
  async fingers() {
    await pass(1);
    const all = [], find = (one) => { if (one.dataset.key) all.push(one); one.children.forEach(find); };
    find(parts.pad);
    all.forEach((one, at) => { one.box = { left: at * 100, top: 0, width: 100, height: 100 }; });
    said.push(all.map((one) => [one.dataset.key, one.children.map((words) => words.textContent).join(" ")]));
    const at = (name) => all.findIndex((one) => one.dataset.key === name) * 100 + 50, group = all.find((one) => one.dataset.key === "a").above, face = (name) => [group.children.find((one) => one.dataset.key === name), at(name)];
    const hold = async (id, name) => { const [one, x] = face(name); await touch(parts.pad, "pointerdown", x, 50, id, one); await pass(0.2); };
    await hold(1, "a");
    await touch(parts.pad, "pointermove", at("b"), 50, 1, parts.pad);           // it slides to the next one
    await pass(0.2);
    await hold(2, "a");
    await touch(parts.pad, "pointerup", at("b"), 50, 1, parts.pad);
    await pass(0.2);
    await touch(parts.pad, "pointermove", (at("a") + at("b")) / 2, 50, 2, parts.pad);        // between two
    await pass(0.2);
    await tell({ app: "Other", controls: { ...pi.news.controls, buttons: { a: "Jump" } } });       // other buttons, while a finger is down
    await pass(0.2);
  },
  /* Devices that lie on their side, in the menu that is on, in a game, and with a controller. */
  async shares() {
    await pass(1);
    const how = () => ["over", "low", "beside"].filter((name) => document.body.classList.contains(name)).join() || "up", menu = pi.news.controls;
    for (const [across, high] of [[390, 763], [568, 320], [844, 390], [1180, 746]]) {
      Object.assign(parts.look, { clientWidth: across, clientHeight: high });
      sideways.matches = across > high;
      sideways.turn();
      await tell({ controls: { ...menu } });
      const found = [across, how()];
      await tell({ controls: { ...menu, menu: false } });
      found.push(how());
      await tell({ controls: { ...menu }, real: ["controller"] });
      found.push(how());
      await tell({ real: [] });
      said.push(found);
    }
  },
  /* A film on a phone that lies on its side. */
  /* An app asks for a text, then somebody taps the field and types, and in the end the app does something else. */
  async typing() {
    await pass(1);
    said.push(parts.strip.hidden);
    await tell({ controls: { ...pi.news.controls, typing: true } });
    await pass(1);
    said.push(parts.strip.hidden, Math.round((now - 1e12) / 100) / 10);
    parts.type.events.focus();
    await pass(1);
    parts.type.value += "a";
    parts.type.events.input();
    await pass(1);
    await tell({ controls: { ...pi.news.controls, typing: false } });
    await pass(30);
    said.push(parts.strip.hidden);
  },
  /* Letters that get lost, and what becomes of Enter then. */
  async lost() {
    await pass(1);
    const enter = async () => { parts.strip.onsubmit({ preventDefault() {} }); await pass(0.5); }, type = async (text) => { parts.type.value += text; parts.type.events.input(); await pass(0.5); };
    const step = (name) => { said.push([name, pi.asked.filter((one) => one.what === "write").map((one) => one.with.text), parts.type.value.replaceAll("\u200b", ""), parts.line.textContent]); pi.asked.length = 0; };
    document.activeElement = parts.type;
    parts.type.events.focus();
    pi.replies.write = { good: true, lost: "" };
    await type("a");
    await enter();
    step("all there");
    pi.replies.write = { good: true, lost: "\u00e9" };
    parts.type.value += "caf\u00e9";
    parts.type.events.input();
    parts.strip.onsubmit({ preventDefault() {} });          // at once, before the answer is there
    await pass(0.5);
    step("one letter that the keyboard does not have");
    pi.replies.write = { good: true, lost: "" };
    await enter();
    step("Enter again");
    pi.replies.write = null;
    parts.type.value += "news of today";
    parts.type.events.input();
    parts.strip.onsubmit({ preventDefault() {} });
    await pass(0.5);
    step("the network is gone");
    pi.replies.write = { good: true, lost: "" };
    await enter();
    step("Enter alone");
    await type("ab\u2026");
    parts.type.value = parts.type.value.slice(0, -1);
    parts.type.events.input();
    await pass(0.5);
    step("three dots are one letter for a phone");
  },
  /* A field turns into one for a password while somebody writes, then into an ordinary one, and is closed in the end. */
  async secret() {
    const come = (its) => { its.focus = () => { const old = document.activeElement; document.activeElement = its; old?.events.blur?.(); its.events.focus(); }; its.blur = () => { document.activeElement = null; its.events.blur(); }; return its; };
    document.createElement = () => come(part());
    const line = () => vm.runInContext("({ type, cover, before })", world), wants = async (more) => { await tell({ controls: { ...pi.news.controls, ...more } }); await pass(0.5); };
    const write = async (text) => { const { type } = line(); type.value += text; type.events.input(); await pass(0.5); };
    const step = (name) => {
      const { type, cover, before } = line(), clean = (text) => text.replaceAll("\u200b", "");
      said.push({ name, kind: type.type || "text", written: clean(type.value), known: clean(before), dots: cover ? cover.children[1].textContent : null, open: document.activeElement === type, lines: parts.strip.children.length, usual: clean(parts.type.value),
        sent: pi.asked.filter((one) => one.what === "write").map((one) => one.with.text), line: parts.line.textContent });
      pi.asked.length = 0;
    };
    pi.replies.write = { good: true, lost: "" };
    await pass(1);
    come(parts.type).focus();
    await write("Ze");
    step("an ordinary field");
    pi.replies.write = { good: true, lost: "\u00e8" };
    await write("\u00e8");
    step("it has not every letter");
    pi.replies.write = { good: true, lost: "" };
    await wants({ secret: true });
    step("it becomes one for a password");
    await write("bra");
    step("three letters");
    pi.replies.write = { good: true, lost: "\u00e9" };
    await write("\u00e9");
    step("a letter that the keyboard does not have");
    pi.replies.write = { good: true, lost: "" };
    line().type.blur();
    await pass(0.5);
    step("the keyboard is closed");
    line().type.focus();
    await write("moon");
    await wants({ secret: false });
    step("an ordinary field again");
    await wants({ secret: true });
    await write("moon");
    await wants({ typing: false, secret: false });
    step("the field is closed");
  },
  /* A computer: its keyboard is there before the first letter as well, and Enter does not send off half a text. */
  async laptop() {
    await pass(1);
    vm.runInContext('has("mouse")', world);
    await tell({ app: "Browser", controls: { ...pi.news.controls, way: "", typing: false } });
    await pass(0.5);
    const holds = () => { const all = pi.asked.filter((one) => one.what === "hold" && one.with.keys).map((one) => one.with.keys.join()); pi.asked.length = 0; return all.filter((one, at) => at === 0 || one !== all[at - 1]); };
    said.push(["before the first letter", holds()]);
    const stroke = async (name) => { await key("keydown", name); await pass(0.05); await key("keyup", name); await pass(0.1); };
    await stroke("h");
    said.push(["a letter", holds()]);
    pi.replies.hold = { good: true, lost: "\u00e9" };
    await stroke("\u00e9");
    pi.replies.hold = 1;
    holds();
    await stroke("Enter");
    said.push(["Enter after a letter that was lost", holds(), parts.line.textContent]);
    await stroke("Enter");
    said.push(["Enter again", holds()]);
  },
  /* Two minutes of video over different networks, and a whole evening with hiccups. */
  async distance() {
    const hiccup = (at) => [at, 0.5];
    for (const [name, late, stops] of [["quiet", 0.005, []], ["busy", 0.08, []], ["one stop", 0.005, [hiccup(40)]], ["again and again", 0.005, [30, 45, 60, 75].map(hiccup)], ["slow in the beginning", 0.005, [[0.2, 0.4], [0.9, 0.4], [1.4, 0.4]]], ["every three seconds", 0.005, Array.from({ length: 36 }, (_, at) => [10 + at * 3, 0.3])], ["uneven", 0.2, []], ["bad in the first ten seconds", 0.005, [[3, 0.2], [5, 0.2], [7, 0.3], [9, 0.24]]]]) {
      const { seen, dry } = await playing(120, () => late, stops);
      said.push([name, seen.filter((_, at) => at % 10 === 9), dry.filter((one) => one > 20).length]);
    }
    const chance = lots(11), stops = [], late = (at) => (at > 900 && at < 1200 ? 0.08 : 0.02);      // for five minutes, somebody else in the house loads something
    for (let at = 40; at < 1790; at += 20 + 80 * chance()) stops.push([at, 0.12 + 0.6 * chance()]);
    const { seen, dry } = await playing(1800, late, stops);
    said.push(["evening", seen, dry, stops]);
  },
  /* What stands beside a menu on a small phone: a cross with round buttons, or words one below the other. */
  async lists() {
    await pass(1);
    Object.assign(parts.look, { clientWidth: 568, clientHeight: 320 });
    sideways.matches = true;
    sideways.turn();
    const menu = pi.news.controls;
    for (const [way, buttons] of [["cross", { a: "OK", b: "Back" }], ["cross", { a: "OK", b: "Back", x: "Delete" }], ["cross", { a: "Play film", b: "Back" }], ["", { b: "Back", start: "Menu" }]]) {
      await tell({ controls: { ...menu, way, buttons } });
      said.push([document.body.classList.contains("lone"), parts.pad.children.map((side) => side.children.map((group) => [group.className, ...group.children.map((one) => one.dataset.key).filter(Boolean)]))]);
    }
  },
  /* The speaker of the page is that of the phone, and says so. */
  async speaker() {
    const words = part();
    parts.hear.querySelector = () => words;
    parts.hear.setAttribute = (name, value) => { parts.hear[name] = value; };
    world.AudioContext = class { state = "suspended"; change(state) { this.state = state; this.onstatechange?.(); return Promise.resolve(); } resume() { return this.change("running"); } suspend() { return this.change("suspended"); } };
    const note = () => said.push([words.textContent, parts.hear["aria-label"], parts.line.textContent]);
    world.navigator.userAgent = "iPhone";
    await pass(1);
    vm.runInContext("sayHeard()", world);
    note();
    for (const device of ["iPhone", "Android", "Windows NT 10.0"]) {
      world.navigator.userAgent = device;
      parts.hear.onclick();
      await pass(1);
      note();
    }
    said.push(pi.asked.filter((one) => one.what === "loud" && Object.keys(one.with || {}).length).length);
  },
  /* A phone on its side: the bar lies on the picture of a game, so it goes away. */
  async loads() {
    await pass(1);
    const note = (when) => said.push([when, document.body.classList.contains("loading"), parts.what.textContent]);
    note("loading");
    await tell({ loading: false });
    note("ready");
    await tell({ app: "", loading: true });
    note("home, whatever it says");
  },
  async bar() {
    await pass(1);
    Object.assign(parts.look, { clientWidth: 844, clientHeight: 390 });
    const gone = () => document.body.classList.contains("away"), line = () => parts.line.textContent, menu = { ...pi.news.controls, menu: true }, game = { ...menu, menu: false };
    await tell({ controls: menu });
    sideways.matches = true;
    sideways.turn();
    await pass(10);
    said.push(["a menu says nothing about it", line() === ""]);
    await tell({ controls: game });
    said.push(["a game begins", gone()]);
    await pass(4);
    said.push(["four seconds", gone()]);
    await pass(2);
    said.push(["six seconds", gone()], ["the line", line()]);
    sideways.matches = false;
    sideways.turn();
    said.push(["the line, upright", line()]);
    sideways.matches = true;
    sideways.turn();
    const press = async () => { parts.pad.events.pointerdown({ target: parts.pad, pointerId: 1, button: 0, preventDefault() {} }); await pass(0.1); };
    said.push(["turned", gone()]);
    await press();
    await pass(1.2);
    said.push(["a second after a press", gone()]);
    parts.edge.onclick();
    said.push(["a touch on the line", gone()]);
    await pass(2);
    said.push(["it can be read", gone()]);
    await pass(1.5);
    said.push(["and goes again", gone()]);
    parts.edge.onclick();
    for (let turn = 0; turn < 12; turn += 1) { await press(); await pass(0.2); }
    said.push(["it also goes while somebody plays all the time", gone()]);
  },
  async film() {
    await pass(1);
    Object.assign(parts.look, { clientWidth: 844, clientHeight: 390 });
    sideways.matches = true;
    sideways.turn();
    const still = () => document.body.classList.contains("still"), tap = (target) => { let kept = true; above.pointerdown({ target, pointerType: "touch", stopPropagation() { kept = false; }, preventDefault() {} }); return kept; };
    await pass(4);
    said.push(["at first", still()]);
    await pass(2);
    said.push(["later", still()], ["the first tap reaches the display", tap(parts.screen)], ["after it", still()], ["the second one", tap(parts.screen)]);
    const hold = parts.pad.children.at(-1).children.at(-1).children[0];
    await touch(parts.pad, "pointerdown", 10, 10, 1, hold);
    await pass(7);
    said.push(["while a button is held", still()]);
    await touch(parts.pad, "pointerup", 10, 10, 1, hold);
    await pass(7);
    said.push(["after that", still()]);
    await tell({ controls: { ...pi.news.controls, film: false } });
    await pass(7);
    said.push(["in a game", still()]);
  },
  /* A phone that is not in yet. */
  async enter() {
    await pass(2);
    const how = () => said.push([parts.how.textContent, ...parts.ways.children.map((one) => one.children[0].textContent)]);
    how();
    await tell({ app: "Arcade" });
    how();
    await tell({ real: ["controller"] });
    how();
    await tell({ app: "", display: false, real: [], hotspot: "" });
    how();
    await tell({ hotspot: "Pi" });
    how();
    said.push(parts.ways.children[0].children.at(-1).textContent);
    pi.answer = { ...pi.answer, others: true };
    await pass(1);
    how();
    said.push(parts["show-code"].hidden);
    pi.answer = { left: 0, alone: true, others: false };
    await pass(60);
    said.push(parts["show-code"].hidden);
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
    things: [{ kind: "folder", id: "Games", name: "Games", size: 17e9, files: 8, code: 0, data: 0, cache: 0, costly: [] }, { kind: "app", id: "arcade", name: "Arcade", size: 1e9, files: 0, code: 7e8, data: 2e8, cache: 1e8, costly: [{ path: ".cache/arcade/moments", title: "Pictures of games", loss: "Games show drawn covers.", size: 6e7 }] }] },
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
    everywhere.resize?.();        // somebody turns the phone, or its bar goes away, while the page still loads
    if (script === "nacl.js") pi.nacl = vm.runInContext("nacl", world);
  }
  await settle();
  await scenes[scene]();
  console.log(JSON.stringify({ asked: pi.asked, said }));
})().catch((error) => { console.error(error); process.exit(1); });
