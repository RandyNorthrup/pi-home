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
  open("off");
}

function close() {
  if (stop) stop();
  stop = null;
  document.body.classList.remove("looking");
}

async function start() {
  close();
  const hello = await stillHere();
  if (!hello.on) { fail("Somebody has turned this off at the display: Settings, Watch from elsewhere."); return; }
  if (!Source) { fail("This browser cannot play the video. Please try another one, or a newer version."); return; }
  const answer = await askAgain("look");
  $("forget").hidden = !answer.known;
  open("look");
  document.body.classList.add("looking");
  if (hello.hands && pad.hidden && localStorage.getItem("buttons") !== "no") show(true);
  $("buttons").hidden = !hello.hands;
  play(answer.ticket);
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
    const { done, value } = await reader.read();
    if (done) return;
    await put(buffer, value);
    if (video.error) throw video.error;
    follow(buffer);
  }
}

function put(buffer, bytes) {
  return new Promise((done, failed) => {
    buffer.addEventListener("updateend", done, { once: true });
    try { buffer.appendBuffer(bytes); } catch (reason) { failed(reason); }
  });
}

/** Stay close to the newest picture, and forget the old ones. */
function follow(buffer) {
  const parts = video.buffered;
  if (!parts.length) return;
  const begin = parts.start(parts.length - 1), end = parts.end(parts.length - 1), behind = end - video.currentTime;
  if (video.currentTime < begin || behind > LOST) video.currentTime = Math.max(begin, end - 0.1);
  else video.playbackRate = behind > FAR ? 1.15 : 1;
  if (video.paused && !document.hidden) video.play().catch(() => {});
  if (video.readyState > 2) say("");
  if (parts.start(0) < video.currentTime - OLD && !buffer.updating) buffer.remove(0, video.currentTime - OLD / 2);
}

function say(text) { if ($("say").textContent !== text) $("say").textContent = text; }

/* ---------- the buttons ---------- */
const KEYS = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "a", Escape: "b", Backspace: "b", x: "x", y: "y", h: "home", q: "lb", e: "rb", 1: "lt", 3: "rt", Tab: "select", " ": "start" };
const down = new Map();       // what is down, and what holds it: a finger or a key
let told = "", telling = false;

/** Tell what is down whenever that changes, and now and then while it stays, because Pi Home lets go of everything that nobody talks about. */
async function tell() {
  if (telling) return;
  telling = true;
  try {
    for (;;) {
      const now = [...new Set([...down.values()].flat())].sort(), text = now.join();
      if (text === told && !now.length) break;
      if (text === told) await wait(150);
      told = text;
      await ask("hold", { down: now });
    }
  } catch { told = ""; } finally { telling = false; }
}

function press(who, words) {
  if (words.length) down.set(who, words); else down.delete(who);
  const on = new Set([...down.values()].flat());
  for (const part of pad.querySelectorAll("[data-key], [data-way]")) part.classList.toggle("on", on.has(part.dataset.key || part.dataset.way));
  tell();
}

/** Which directions a finger on the cross means. Between two of them it means both. */
function ways(event) {
  const box = $("cross").getBoundingClientRect(), x = (event.clientX - box.left) / box.width - 0.5, y = (event.clientY - box.top) / box.height - 0.5;
  if (Math.hypot(x, y) < 0.09) return [];
  const found = [];
  if (Math.abs(x) > Math.abs(y) * 0.45) found.push(x < 0 ? "left" : "right");
  if (Math.abs(y) > Math.abs(x) * 0.45) found.push(y < 0 ? "up" : "down");
  return found;
}

pad.addEventListener("pointerdown", (event) => {
  const key = event.target.closest("[data-key]"), cross = event.target.closest("#cross");
  if (!key && !cross) return;
  event.preventDefault();
  (key || cross).setPointerCapture(event.pointerId);
  press(event.pointerId, key ? [key.dataset.key] : ways(event));
});
pad.addEventListener("pointermove", (event) => {
  if (down.has(event.pointerId) && event.target.closest("#cross")) {
    const now = ways(event);
    if (now.join() !== down.get(event.pointerId).join() && now.length) press(event.pointerId, now);
  }
});
for (const end of ["pointerup", "pointercancel", "lostpointercapture"]) pad.addEventListener(end, (event) => { if (down.has(event.pointerId)) press(event.pointerId, []); });
pad.addEventListener("contextmenu", (event) => event.preventDefault());

const typing = (event) => $("look").hidden || pad.hidden || event.ctrlKey || event.metaKey || event.altKey || event.target.closest("button, a, summary, input");
addEventListener("keydown", (event) => {
  const word = KEYS[event.key.length === 1 ? event.key.toLowerCase() : event.key];
  if (!word || typing(event)) return;
  event.preventDefault();
  if (!event.repeat) press(event.code, [word]);
});
addEventListener("keyup", (event) => { if (down.has(event.code)) press(event.code, []); });
addEventListener("blur", () => { for (const who of [...down.keys()]) press(who, []); });

function show(on) {
  pad.hidden = !on;
  $("buttons").textContent = on ? "Hide the buttons" : "Show the buttons";
}

$("buttons").onclick = () => {
  show(pad.hidden);
  localStorage.setItem("buttons", pad.hidden ? "no" : "yes");
  $("buttons").blur();
};

/* ---------- the rest ---------- */
$("full").onclick = () => {
  $("full").blur();
  if (document.fullscreenElement) document.exitFullscreen();
  else if (stage.requestFullscreen) stage.requestFullscreen().catch(() => {});
  else if (video.webkitEnterFullscreen) video.webkitEnterFullscreen();
};
$("link").onclick = async () => {
  $("address").textContent = `${location.origin}/live.mp4?key=${await askAgain("link")}`;
  $("address").hidden = false;
};
$("forget").onclick = async () => {
  await ask("forget").catch(() => {});
  localStorage.removeItem("phone");
  pair = null;
  close();
  await enterHere();
};
$("retry").onclick = () => refresh().catch(() => {});
$("apps").href = `http://${location.hostname}/`;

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

/* A page that nobody sees needs no video. */
document.addEventListener("visibilitychange", () => { if (document.hidden) close(); else if (!$("look").hidden) refresh(); });
(location.hash.length > 1 ? scanned(location.hash.slice(1)) : Promise.resolve()).catch(() => {}).then(refresh);
