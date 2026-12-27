"use strict";

/* The page that shows the display. The video comes as pieces of an MP4 file, one for each
   picture. They go into the player as they arrive, and it stays close to the newest one. */

const video = $("screen"), stage = $("stage"), pad = $("pad");
const FAR = 0.35, LOST = 1.5, OLD = 20;       // seconds behind the newest picture: play faster, jump, and throw away
const wait = (milliseconds) => new Promise((done) => setTimeout(done, milliseconds));
let stop = null, ending = 0;

/* ---------- who this is ---------- */
/** The pair of keys of this phone. Pi Home remembers one half, if somebody wants that. */
let pair = null;
function ownKeys() {
  if (pair) return pair;
  try {
    pair = nacl.box.keyPair.fromSecretKey(toBytes(localStorage.getItem("phone")));
  } catch {
    pair = nacl.box.keyPair();
  }
  return pair;
}

function whoAmI() {
  const text = navigator.userAgent;
  return [["iPhone", "iPhone"], ["iPad", "iPad"], ["Android", "Android"], ["Mac OS", "Mac"], ["Windows", "Windows"], ["CrOS", "Chromebook"], ["Linux", "Linux"]].find(([mark]) => text.includes(mark))?.[1] || "Something else";
}

/** Whether Pi Home knows this phone and lets it in without a code. */
async function comeBack(hello) {
  if (!localStorage.getItem("phone")) return false;
  const shared = nacl.box.before(toBytes(hello.key), ownKeys().secretKey);
  const answer = await send("/api/return", { key: toText(ownKeys().publicKey), sealed: seal(shared, { again: true }) }).catch(() => { throw new Away(); });
  if (!answer.ok) return false;
  const reply = await answer.json();
  if (!unseal(shared, reply.sealed).ok) return false;
  line = { session: reply.session, shared, count: 0 };
  remember();
  return true;
}

/** Ask, and come in again by itself if Pi Home has started anew. */
async function askAgain(what, data) {
  try {
    return await ask(what, data);
  } catch (reason) {
    if (!(reason instanceof Outside) || !(await comeBack(await stillHere()))) throw reason;
    return ask(what, data);
  }
}

/* ---------- the video ---------- */
const Source = self.ManagedMediaSource || self.MediaSource;

function fail(text) {
  $("why").textContent = text;
  close();
  deaf();
  open("off");
}

function close() {
  if (stop) stop();
  stop = null;
  document.body.classList.remove("looking", "over");
}

async function start() {
  close();
  const hello = await stillHere();
  showWeak(hello.supply);
  if (!hello.on) { fail("Somebody has turned this off at the display: Settings, Watch from elsewhere."); return; }
  if (!Source) { fail("This browser cannot play the video. Please try another one, or a newer version."); return; }
  const answer = await askAgain("look");
  $("forget").hidden = !answer.known;
  open("look");
  document.body.classList.add("looking");
  startHearing(hello.display);
  hands = hello.hands;
  $("modes").hidden = !hands;
  lie();
  real = hello.controllers;
  show(localStorage.getItem("mode") || "both");
  if (mode === "buttons") say(""); else play(answer.ticket);
}

/** Play until something goes wrong, and then begin again. */
async function play(ticket) {
  const cancel = new AbortController(), mine = ending += 1;
  let begun = 0;
  stop = () => { ending += 1; cancel.abort(); video.removeAttribute("src"); video.srcObject = null; video.load(); };
  say("Connecting …");
  try {
    const answer = await fetch(`/live.mp4?ticket=${encodeURIComponent(ticket)}`, { cache: "no-store", signal: cancel.signal });
    if (!answer.ok) throw new No((await answer.json()).error);
    begun = Date.now();
    await feed(answer);
  } catch (reason) {
    if (mine === ending) console.info(reason);
  }
  if (mine !== ending) return;
  say("One moment …");
  await wait(Date.now() - begun < 5000 ? 3000 : 300);
  if (mine === ending && !document.hidden) refresh().catch(() => fail("The Raspberry Pi does not answer. Is this phone in the same network?"));
}

async function feed(answer) {
  const kind = answer.headers.get("Content-Type"), source = new Source(), reader = answer.body.getReader();
  if (!Source.isTypeSupported(kind)) throw new Error(`cannot play ${kind}`);
  const ready = new Promise((done) => source.addEventListener("sourceopen", done, { once: true }));
  video.disableRemotePlayback = true;
  if (self.ManagedMediaSource) video.srcObject = source; else video.src = URL.createObjectURL(source);
  await ready;
  if (video.src) URL.revokeObjectURL(video.src);
  const buffer = source.addSourceBuffer(kind);
  source.duration = Infinity;
  video.play().catch(() => {});
  for (;;) {
    const { done: over, value } = await reader.read();
    if (over) return;
    await done(buffer, () => buffer.appendBuffer(value));
    if (video.error) throw video.error;
    await follow(buffer);
  }
}

/** The player does one thing after the other, and complains if somebody does not wait for that. */
function done(buffer, work) {
  return new Promise((finished, failed) => {
    buffer.addEventListener("updateend", finished, { once: true });
    try { work(); } catch (reason) { failed(reason); }
  });
}

/** Stay close to the newest picture, and forget the old ones. */
async function follow(buffer) {
  const parts = video.buffered;
  if (!parts.length) return;
  const begin = parts.start(parts.length - 1), end = parts.end(parts.length - 1), behind = end - video.currentTime;
  if (video.currentTime < begin || behind > LOST) video.currentTime = Math.max(begin, end - 0.1);
  else video.playbackRate = behind > FAR ? 1.15 : 1;
  if (video.paused && !document.hidden) video.play().catch(() => {});
  if (video.readyState > 2) say("");
  if (parts.start(0) < video.currentTime - OLD) await done(buffer, () => buffer.remove(0, video.currentTime - OLD / 2));
}

function say(text) { if ($("say").textContent !== text) $("say").textContent = text; }

/* ---------- the buttons ---------- */
const KEYS = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "a", Escape: "b", Backspace: "b", x: "x", y: "y", h: "home", q: "lb", e: "rb", 1: "lt", 3: "rt", Tab: "select", " ": "start" };
const AGAIN = 150, PACE = 40, BRIEF = 50, AWAKE = 20000;        // milliseconds: tell again what is held, tell how something moves, the least that a button is down, and keep the controller
const down = new Map();       // what is down, and what holds it: a finger, a key, or a controller at this phone
const lean = {};              // where the sticks are, from -1 to 1. One that rests is not in here
const glass = {};             // where fingers are on the picture, from 0 to 1
const pending = [];             // what Pi Home has to hear, in order. A short tap is not lost, however slow the network is
let last = null, said = 0, telling = false, pads = false, touches = false, wake = () => {};
const held = () => [...new Set([...down.values()].flat())].sort();
const rest = (milliseconds) => new Promise((go) => { wake = go; setTimeout(go, milliseconds); });

/** What is pressed now. ``parts`` is everything that comes and goes, and not where it is. A page that has only used one kind says nothing about the other. */
function state() {
  const buttons = held(), fingers = Object.keys(glass);
  return {
    parts: [...buttons, ...Object.keys(lean).map((name) => `stick ${name}`), ...fingers.map((name) => `finger ${name}`)],
    words: { ...(pads && { down: buttons, sticks: { ...lean } }), ...(touches && { fingers: { ...glass } }) },
  };
}
const same = (one, other) => Boolean(one && other) && one.parts.join() === other.parts.join();

/** Something has changed. If it has only moved, the newest place is enough. */
function note() {
  const now = state();
  if (pending.length && same(pending.at(-1), now)) pending[pending.length - 1] = now; else pending.push(now);
  wake();
  tell();
}

/** Tell Pi Home, and now and then also what stays, because it lets go of everything that nobody talks about. */
async function tell() {
  if (telling) return;
  telling = true;
  try {
    for (;;) {
      if (!pending.length) {
        if (!last?.parts.length) break;
        await rest(AGAIN);
        if (!pending.length) pending.push(last);
      }
      const gone = Date.now() - said, moves = pending.length === 1 && pending[0] !== last && same(pending[0], last);
      if (moves && gone < PACE) { await rest(PACE - gone); continue; }
      if (gone < BRIEF && last?.parts.some((part) => !pending[0].parts.includes(part))) await wait(BRIEF - gone);
      last = pending.shift();
      said = Date.now();
      say(await askAgain("hold", last.words) ? "" : "Four phones have a controller already.");
    }
  } catch {
    pending.length = 0;
    last = null;
  } finally { telling = false; }
}
/** Linux needs a moment for a new controller or touch screen, and the first press would be lost. So they are there as soon as the page shows them, and stay as long as it does. */
function greet() {
  if (document.hidden || $("look").hidden || !hands) return;
  touches = true;
  pads = !pad.hidden || mine > 0 || down.size > 0 || Object.keys(lean).length > 0;
  note();
}
setInterval(greet, AWAKE);

function press(who, words) {
  if (words.length) down.set(who, words); else down.delete(who);
  pads = true;
  note();
  const on = new Set(held());
  for (const part of pad.querySelectorAll("[data-key], [data-way]")) part.classList.toggle("on", on.has(part.dataset.key || part.dataset.way));
}

/** ``x`` and ``y``: how far the finger is from the middle, 1 for the edge. */
function push(name, x, y) {
  const far = Math.hypot(x, y), most = Math.max(1, far), knob = pad.querySelector(`[data-stick=${name}] b`);
  if (far < 0.08) delete lean[name]; else lean[name] = [Math.round(x / most * 100) / 100, Math.round(y / most * 100) / 100];
  knob.style.translate = `${x / most * 60}% ${y / most * 60}%`;
  pads = true;
  note();
}

/** Where a finger is on a part, from -1 to 1. */
function place(part, event) {
  const box = part.getBoundingClientRect();
  return [(event.clientX - box.left) / box.width * 2 - 1, (event.clientY - box.top) / box.height * 2 - 1];
}

/** Which directions a finger on the cross means. Between two of them it means both. */
function ways(part, event) {
  const [x, y] = place(part, event), found = [];
  if (Math.hypot(x, y) < 0.18) return [];
  if (Math.abs(x) > Math.abs(y) * 0.45) found.push(x < 0 ? "left" : "right");
  if (Math.abs(y) > Math.abs(x) * 0.45) found.push(y < 0 ? "up" : "down");
  return found;
}

const fingers = new Map();      // what each finger does: a function for when it moves, and one for when it goes
function finger(part, begin) {
  part.addEventListener("pointerdown", (event) => {
    const does = event.button ? null : begin(event);
    if (!does) return;
    event.preventDefault();
    (does.part || part).setPointerCapture(event.pointerId);
    fingers.set(event.pointerId, does);
  });
  part.addEventListener("pointermove", (event) => fingers.get(event.pointerId)?.move?.(event));
  for (const end of ["pointerup", "pointercancel", "lostpointercapture"]) part.addEventListener(end, (event) => {
    const does = fingers.get(event.pointerId);
    fingers.delete(event.pointerId);
    does?.end(end);
  });
  part.addEventListener("contextmenu", (event) => event.preventDefault());
}

finger(pad, (event) => {
  const key = event.target.closest("[data-key]"), cross = event.target.closest(".cross"), stick = event.target.closest(".stick"), who = event.pointerId;
  const end = () => press(who, []);
  if (key) { press(who, [key.dataset.key]); return { part: key, end }; }
  if (cross) {
    press(who, ways(cross, event));
    return { part: cross, end, move(now) { const words = ways(cross, now); if (words.length && words.join() !== down.get(who)?.join()) press(who, words); } };
  }
  if (!stick) return null;
  const name = stick.dataset.stick, move = (now) => push(name, ...place(stick, now).map((far) => far / 0.7));
  move(event);
  return { part: stick, move, end: () => push(name, 0, 0) };
});

/** Where a finger is in the picture, from 0 to 1. It may have black edges, and those do not count. */
function spot(event) {
  const box = video.getBoundingClientRect(), wide = video.videoWidth || 16, high = video.videoHeight || 9, size = Math.min(box.width / wide, box.height / high);
  return [(event.clientX - box.left - box.width / 2) / (wide * size) + 0.5, (event.clientY - box.top - box.height / 2) / (high * size) + 0.5];
}
const inside = (places) => places.map((part) => Math.round(Math.max(0, Math.min(1, part)) * 10000) / 10000);

/* A finger on the picture is a finger on the display. With a stick instead of the cross, it is the right stick: it begins where the finger is. */
finger(video, (event) => {
  if (!hands) return null;
  const { clientX: x, clientY: y } = event, name = String(Math.abs(event.pointerId));
  if (mode === "both" && document.body.classList.contains("sticky")) return { move: (now) => push("right", (now.clientX - x) / 70, (now.clientY - y) / 70), end: () => push("right", 0, 0) };
  const at = spot(event), put = (places) => { touches = true; if (places) glass[name] = inside(places); else delete glass[name]; note(); };
  if (at.some((part) => part < 0 || part > 1)) return null;
  put(at);
  return { move: (now) => put(spot(now)), end: () => put(null) };
});

const typing = (event) => $("look").hidden || !hands || event.ctrlKey || event.metaKey || event.altKey || event.target.closest("button, a, summary, input");
addEventListener("keydown", (event) => {
  const word = KEYS[event.key.length === 1 ? event.key.toLowerCase() : event.key];
  if (!word || typing(event)) return;
  event.preventDefault();
  if (!event.repeat) press(event.code, [word]);
});
addEventListener("keyup", (event) => { if (down.has(event.code)) press(event.code, []); });
addEventListener("blur", () => { for (const who of [...down.keys()]) press(who, []); for (const name of Object.keys(lean)) push(name, 0, 0); });

/* A controller at this phone or computer is one at the Raspberry Pi. */
const STANDARD = ["a", "b", "x", "y", "lb", "rb", "lt", "rt", "select", "start", "", "", "up", "down", "left", "right", "home"];
let mine = 0;       // how many there are
function listen() {
  const found = [...(navigator.getGamepads?.() || [])].filter((one) => one?.connected && one.mapping === "standard");
  if (found.length !== mine) { mine = found.length; chosen = false; fit(); }
  if (!found.length) {        // it is gone, and may have held something
    if (down.has("pad")) press("pad", []);
    for (const name of sticks) push(name, 0, 0);
    sticks.clear();
    return;
  }
  requestAnimationFrame(listen);
  if ($("look").hidden || !hands) return;
  const words = found.flatMap((one) => one.buttons.map((button, number) => (button.value > 0.4 ? STANDARD[number] : "")).filter(Boolean)).sort();
  if (words.join() !== (down.get("pad") || []).join()) press("pad", words);
  for (const [name, at] of [["left", 0], ["right", 2]]) {
    const [x, y] = found.map((one) => one.axes.slice(at, at + 2)).sort((one, other) => Math.hypot(...other) - Math.hypot(...one))[0], still = Math.hypot(x, y) < 0.12;
    const before = lean[name] || [0, 0];
    if (still ? sticks.has(name) : Math.hypot(x - before[0], y - before[1]) > 0.02) push(name, still ? 0 : x, still ? 0 : y);
    if (still) sticks.delete(name); else sticks.add(name);
  }
}
const sticks = new Set();       // those that such a controller moves
addEventListener("gamepadconnected", () => { if (!mine) listen(); });

/* ---------- what the page shows ---------- */
let mode = "both", hands = false, real = 0, chosen = false;       // real: controllers at the Raspberry Pi. chosen: whether somebody wants the buttons although there is one

/** The picture with the buttons, only the picture for one more display, or only the buttons for a controller. */
function show(what) {
  mode = hands ? what : "picture";
  fit();
  for (const button of $("modes").children) button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
}

/** Nobody needs the buttons on the glass while there is a real controller. They come back by themselves. */
function fit() {
  const spare = mode === "both" && real + mine > 0 && !chosen;
  pad.hidden = mode === "picture" || spare;
  document.body.classList.toggle("pressing", !pad.hidden);
  document.body.classList.toggle("padonly", mode === "buttons");
  $("spare").hidden = !spare;
  $("swap").hidden = pad.hidden || mode !== "both";
  $("drag").hidden = $("swap").hidden || !document.body.classList.contains("sticky");
  greet();
}

/** Somebody has plugged in a controller, or taken it away. */
function count(now) {
  if (now === real) return;
  real = now;
  chosen = false;
  fit();
}

function swap(on) {
  document.body.classList.toggle("sticky", on);
  $("swap").textContent = on ? "Use the cross" : "Use a stick";
  fit();
}

for (const button of $("modes").children) button.onclick = () => {
  const before = mode;
  chosen = true;
  localStorage.setItem("mode", button.dataset.mode);
  show(button.dataset.mode);
  button.blur();
  if ((before === "buttons") !== (mode === "buttons")) refresh();      // the video begins or ends
};
$("swap").onclick = () => {
  localStorage.setItem("stick", document.body.classList.contains("sticky") ? "no" : "yes");
  swap(localStorage.getItem("stick") === "yes");
  $("swap").blur();
};
/* The picture fills a phone or a tablet that lies on its side, unless somebody wants to see the rest of the page. */
const lying = matchMedia("(orientation: landscape) and (max-height: 540px), (orientation: landscape) and (pointer: coarse)");
let more = false;
function lie() {
  const over = !$("look").hidden && (Boolean(document.fullscreenElement) || lying.matches && !more);
  document.body.classList.toggle("over", over);
  $("full").textContent = document.fullscreenElement ? "Leave full screen" : over ? "More" : "Full screen";
}
lying.addEventListener("change", lie);
document.addEventListener("fullscreenchange", lie);
$("full").onclick = () => {
  $("full").blur();
  if (document.fullscreenElement) { document.exitFullscreen(); return; }
  if (document.body.classList.contains("over")) more = true;
  else {
    more = false;
    if (stage.requestFullscreen) stage.requestFullscreen().catch(() => {});
    else if (!lying.matches && video.webkitEnterFullscreen) video.webkitEnterFullscreen();      // an iPhone that is upright
  }
  lie();
};

/* ---------- the rest ---------- */
$("link").onclick = async () => {
  $("address").textContent = `${location.origin}/live.mp4?key=${await askAgain("link")}`;
  $("address").hidden = false;
};
$("invite").onclick = async () => {
  $("invited").textContent = await askAgain("invite");
  $("invited").hidden = false;
};
$("forget").onclick = async () => {
  await ask("forget").catch(() => {});
  localStorage.removeItem("phone");
  pair = null;
  close();
  await enterHere();
};
$("retry").onclick = () => refresh().catch(() => {});
swap(localStorage.getItem("stick") === "yes");
$("apps").href = `http://${location.hostname}/?apps`;

async function enterHere() {
  await enter();
  const app = (await stillHere()).app;
  $("busy").hidden = !app;
  $("busy").textContent = app ? `${app} is on, and has the display. The home screen can show the code: hold the home button of the controller to get there.` : "";
}

/** Pi Home remembers this phone, so that it needs no code the next time. */
async function keepMe() {
  await ask("keep", { name: whoAmI() });
  localStorage.setItem("phone", toText(ownKeys().secretKey));
}

/** Somebody has scanned the picture on the display. The code is in the address, and that is nobody's business later. */
async function scanned(code) {
  history.replaceState(null, "", location.pathname);
  try {
    await comeIn(code);
    await keepMe();
  } catch (reason) {
    if (!(reason instanceof No)) throw reason;      // the picture is an old one. Perhaps this phone is known already
  }
}

/** The code was right, or this phone is known already. */
async function refresh() {
  try {
    const hello = await stillHere();
    if (!line && !(await comeBack(hello))) { await enterHere(); return; }
    if ($("again").checked && !$("enter").hidden) await keepMe();
    await start();
  } catch (reason) {
    if (reason instanceof Outside) await enterHere();
    else fail(reason instanceof No ? reason.message : "The Raspberry Pi does not answer. Is this phone in the same network?");
  }
}

/* Where the buttons lie on the picture, this takes them away, and it fades while nobody touches the page. */
$("veil").onclick = () => { document.body.classList.toggle("bare"); $("veil").blur(); };
let fading = 0;
function stir() {
  document.body.classList.remove("still");
  clearTimeout(fading);
  fading = setTimeout(() => document.body.classList.add("still"), 4000);
}
for (const what of ["pointerdown", "pointermove", "keydown"]) document.addEventListener(what, stir, { passive: true });

/* Whether a controller has come or gone. The video itself does not tell. */
keep(async () => {
  if ($("look").hidden) return;
  const now = await stillHere();
  count(now.controllers);
  showWeak(now.supply);
}, () => 2500);

/* A page that nobody sees needs no video. */
document.addEventListener("visibilitychange", () => { if (document.hidden) { close(); deaf(); } else if (!$("look").hidden) refresh(); });
(location.hash.length > 1 ? scanned(location.hash.slice(1)) : Promise.resolve()).catch(() => {}).then(refresh);
