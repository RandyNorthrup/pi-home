"use strict";

/* The page that shows the display. The video comes as pieces of an MP4 file, one for each
   picture. They go into the player as they arrive, and it stays close to the newest one.
   What somebody presses is in pad.js, and the sound in hear.js. */

const NEAR = 0.07, FAR = 0.4, LOST = 1.5, OLD = 20;      // seconds behind the newest picture: the least, the most that is wanted, jump, and throw away
const SPARE = 0.06;         // seconds that are still there when the next picture comes. More than that only makes everything late
const STOP = 0.25;          // seconds without a picture from which on the network has stopped, and is not only uneven
const SILENT = "The Raspberry Pi does not answer. Is this device in the same network?";
let stop = null, ending = 0;
let now = null;                               // how things are at the Raspberry Pi (see Watch.news in watch.py)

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
  if (text.includes("Mac OS") && navigator.maxTouchPoints > 1 && !text.includes("iPhone")) return "iPad";       // it says that it is a Mac
  return [["iPhone", "iPhone"], ["iPad", "iPad"], ["Android", "Android"], ["Mac OS", "Mac"], ["Windows", "Windows"], ["CrOS", "Chromebook"], ["Linux", "Linux"]].find(([mark]) => text.includes(mark))?.[1] || "Something else";
}

/** The word for it in a sentence, and beside the speaker, so that nobody takes that for the sound of the TV. */
function thisDevice() {
  const name = whoAmI();
  return /iPhone|iPad/.test(name) ? name : name !== "Android" ? "computer" : Math.min(self.screen?.width || 0, self.screen?.height || 0) < 600 ? "phone" : "tablet";
}

/** Whether Pi Home knows this phone and lets it in without a code. */
async function comeBack(hello) {
  if (!localStorage.getItem("phone")) return false;
  const shared = nacl.box.before(toBytes(hello.key), ownKeys().secretKey);
  const answer = await send("/api/return", { key: toText(ownKeys().publicKey), sealed: seal(shared, { again: true }) }).catch(() => { throw new Away(); });
  if (!answer.ok) return false;
  take(await answer.json(), shared);
  return true;
}

/** This phone is in. ``shared``: what seals the messages. */
function take(reply, shared) {
  if (!unseal(shared, reply.sealed).ok) throw new No("That did not work. Please try again.");
  line = { session: reply.session, shared, count: 0 };
  remember();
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

/** Pi Home remembers this phone, so that it needs no code the next time. */
async function keepMe() {
  await ask("keep", { name: whoAmI() });
  localStorage.setItem("phone", toText(ownKeys().secretKey));
}

/* ---------- coming in ---------- */
/* The page asks by itself, once. Then the code is on the display and on the phones that are in,
   and somebody with a controller can say yes (see asking.py). */
let asking = 0, knocked = false, answered = {};      // answered: what the Raspberry Pi has said to that last
const entering = () => !$("enter").hidden;

async function enterHere() {
  close();
  deaf();
  line = null;
  remember();
  const hello = await stillHere();
  now = { ...now, ...hello };
  if (hello.free && Date.now() - freed > 5000) {
    freed = Date.now();
    try { await comeInFree(); await refresh(); return; } catch { /* then with the code */ }
  }
  open("enter");
  answered = {};
  sayHow();
  if (hello.app === "" && hello.display) $("code").focus({ preventScroll: true });
  if (knocked) { $("show-code").hidden = false; return; }        // somebody has just put this device out, or it wants to be forgotten
  knock();
}

/** Ask again and again, until somebody lets this phone in or nobody can say yes any more. */
async function knock(fresh = false) {
  const mine = asking += 1;
  knocked = true;
  let shown = false, again = fresh;
  $("code-label").hidden = $("code-go").hidden = false;
  while (mine === asking && entering()) {
    if (!document.hidden) {
      const answer = await send("/api/ask", { key: toText(ownKeys().publicKey), again, shown }).then((got) => (got.ok ? got.json() : null)).catch(() => null);
      if (mine !== asking || !entering()) return;
      if (answer) { again = false; shown = true; }
      try {
        if (answer?.code) { await comeIn(answer.code); await keepMe(); await refresh(); return; }
        if (answer?.session) {
          take(answer, nacl.box.before(toBytes((await stillHere()).key), ownKeys().secretKey));
          await settle();
          return;
        }
      } catch (reason) { console.info(reason); }
      answered = answer || {};
      sayHow();
      $("show-code").hidden = answered.left !== 0;
      if (answered.left === 0) return;
    }
    await wait(1000);
  }
}

/** What helps here, and nothing that does not. */
function sayHow() {
  const { left = 1, alone = true, others = now.others } = answered, { app, display, hotspot } = now, pad = now.real?.includes("controller"), texts = [];
  $("how").textContent = display && !app ? "The display of the Raspberry Pi shows six letters and digits. Type them here."
    : others ? "A phone or computer that is in already shows six letters and digits now. Type them here."
    : pad ? "Somebody with the controller of the Raspberry Pi can let this device in."
    : app ? `${app} is on and has the display, so it cannot show a code at the moment.` : "The Raspberry Pi has no display that could show a code.";
  if (pad) texts.push(["With the controller", alone ? "Hold the home button in its middle and press right as well, until this page goes on. That takes two seconds." : "Several devices are asking at the moment, and nobody can see which one a controller means. Please close this page on the others.", alone && left]);
  if (app && display && !others) texts.push(["With the display", `Leave ${app}: hold the home button of the controller, the Windows key of the keyboard, or Back on the remote control for a second. Then the code is on the display.`]);
  if (!display && !others && hotspot !== null) texts.push(["With its own Wi-Fi", hotspot ? `Join the Wi-Fi ${hotspot} of the Raspberry Pi with this device and open this page again. It needs no code there. The installer has told its password at the end. A device that is in shows it as a code for the camera, behind the green button of the home screen.` : "Switch the Raspberry Pi off and on again. For 15 minutes after that it makes a Wi-Fi of its own, and there this page needs no code."]);
  if (!display && !others && !pad) texts.push(["With a controller", "Plug a game controller into the Raspberry Pi. It can let this device in."]);
  const text = JSON.stringify(texts);
  if ($("ways").text === text) return;
  $("ways").text = text;
  $("ways").replaceChildren(...texts.map(([title, words, drawn]) => element("section", {}, element("h2", { textContent: title }), drawn && controller(), element("p", { textContent: words }))));
}

/** A drawing of a controller, with the two places to press. */
function controller() {
  const picture = drawing("svg", { viewBox: "0 0 200 120", class: "controller", role: "img", "aria-label": "The home button in the middle, and right on the cross" });
  picture.append(drawing("path", { d: "M55 14h90c28 0 41 22 47 56 4 25-1 40-14 40-14 0-23-23-36-30H58c-13 7-22 30-36 30C9 110 4 95 8 70 14 36 27 14 55 14z", class: "body" }),
    drawing("path", { d: "M54 34h12v12h12v12H66v12H54V58H42V46h12z", class: "part" }), drawing("path", { d: "M66 46h12v12H66z", class: "hot" }), drawing("circle", { cx: 100, cy: 34, r: 9, class: "hot" }),
    ...[[146, 36], [158, 49], [134, 49], [146, 62]].map(([cx, cy]) => drawing("circle", { cx, cy, r: 6, class: "part" })));
  return picture;
}

$("show-code").onclick = () => { $("show-code").hidden = true; knock(true); };
$("code-form").onsubmit = (event) => {
  event.preventDefault();
  attempt(async () => {
    const code = $("code").value.replace(/\s/g, "").toUpperCase();
    if (code.length !== 6) throw new No("The code has six letters and digits.");
    await comeIn(code);
    $("code").value = "";
    await settle();
  }, $("code-form"));
};
async function settle() {
  if ($("again").checked) await keepMe();
  await refresh();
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
    await start();
  } catch (reason) {
    if (reason instanceof Outside) await enterHere().catch(() => fail(SILENT)); else fail(reason instanceof No ? reason.message : SILENT);
  }
}

/* ---------- the video ---------- */
const Source = self.ManagedMediaSource || self.MediaSource;

function fail(text, only = false) {
  $("why").textContent = text;
  $("only").hidden = !only;
  close();
  deaf();
  open("off");
  fit();
}

function close() {
  if (stop) stop();
  stop = null;
  document.body.classList.remove("looking", "over", "flat", "low", "beside", "lone", "still");
}

async function start() {
  close();
  const hello = await stillHere();
  if (!hello.on) { fail("Somebody has turned this off at the display: Settings, Watch from elsewhere."); return; }
  hands = hello.hands;
  mode = hands ? localStorage.getItem("mode") || "both" : "picture";
  if (!Source && mode !== "buttons") { fail(/iPhone|iPad/.test(whoAmI()) ? "This browser cannot show the video. It needs iOS or iPadOS 17.1 or newer." : "This browser cannot show the video. Please try another one, or a newer version.", hands); return; }
  const answer = await askAgain("look", { name: whoAmI() });
  $("forget").hidden = !answer.known;
  open("look");
  document.body.classList.add("looking");
  lie();
  peek(6000);
  learn(hello);
  show(mode);
  startHearing();
  if (here.size && !real.length && hands) hint(explain(), 9000);
  if (mode === "buttons") { say(""); stop = () => {}; } else play(answer.ticket);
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
  if (mine === ending && !document.hidden) refresh();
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
  distance.begin(Math.min(distance.aim, 0.2), Date.now());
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

/** How far behind the newest picture the player stays. Whoever plays sees each press so much later, so it is as little as
    this network allows: the page sees how much was left whenever a picture came, and goes nearer or away. */
class Distance {
  constructor() { this.least = NEAR; this.begin(0.1, 0); }

  begin(aim, now) { Object.assign(this, { aim, spare: Infinity, newest: 0, begun: now, judged: now, last: now, calm: now, close: 0, lower: 0, dry: 0, row: 0 }); }

  /** A picture has come. ``behind``: how much there is to play, ``end``: when the newest picture is due. */
  came(behind, end, now) {
    if (this.dry) this.waited(now);
    this.spare = Math.min(this.spare, behind - Math.max(0, end - this.newest));
    Object.assign(this, { newest: end, last: now });
    if (now - this.judged < 3000) return;
    if (now - Math.max(this.close + 5000, this.lower) > 10000) { this.lower = now; this.least = Math.max(NEAR, this.least * 0.7); }
    if (now - this.calm > 10000 && behind < this.aim + 0.08 && this.spare > SPARE && this.aim > this.least) {
      this.aim = Math.max(this.least, this.aim - this.spare + SPARE);
    }
    this.judged = now;
    this.spare = Infinity;
  }

  /** The player has nothing left, because the network was slower. */
  ranDry(now) { if (now - this.begun > 2000) this.dry ||= now; }          // in the beginning, that says nothing

  /** The next picture is there. The player was too near, unless the network has stopped for a moment: no distance that somebody
      wants to play with would have been enough for that. So it stays where it is then, unless that happens again and again. */
  waited(now) {
    const uneven = now - this.last < STOP * 1000;
    this.row = now - this.calm < 10000 ? this.row + 1 : 1;
    if (uneven || this.row > 2) {
      this.aim = Math.min(FAR, this.aim + Math.min((now - this.dry) / 1000, STOP) + 0.02);
      if (uneven && now - this.close < 60000) this.least = this.aim;            // the second time in a minute, so it takes a while to come near again
      if (uneven) this.close = now;
    }
    Object.assign(this, { calm: now, dry: 0, spare: Infinity, judged: now });
  }
}
const distance = new Distance();

/** Stay close to the newest picture, and forget the old ones. */
async function follow(buffer) {
  const parts = video.buffered;
  if (!parts.length) return;
  const begin = parts.start(parts.length - 1), end = parts.end(parts.length - 1), behind = end - video.currentTime, { aim } = distance;
  if (video.currentTime < begin || behind > LOST) video.currentTime = Math.max(begin, end - aim);
  else video.playbackRate = behind > aim + 0.25 ? 1.25 : behind > aim + 0.05 ? 1.08 : behind < aim - 0.03 ? 0.95 : 1;
  distance.came(behind, end, Date.now());
  if (video.paused && !document.hidden) video.play().catch(() => {});
  if (video.readyState > 2) say("");
  if (parts.start(0) < video.currentTime - OLD) await done(buffer, () => buffer.remove(0, video.currentTime - OLD / 2));
}

video.addEventListener("waiting", () => distance.ranDry(Date.now()));

function say(text) { if ($("say").textContent !== text) $("say").textContent = text; }

/* ---------- the news ---------- */
/** The Raspberry Pi tells at once what changes: the app, the buttons for it, and what people hold there. */
function learn(fresh) {
  const old = now || {};
  now = { ...old, ...fresh };
  showWeak(now.supply);
  if (entering()) { sayHow(); return; }
  if (!$("off").hidden) { if (now.on && !old.on) refresh(); return; }
  if ($("look").hidden) return;
  if (!now.on) { fail("Somebody has turned this off at the display: Settings, Watch from elsewhere."); return; }
  if (now.app !== playing) peek(6000);
  playing = now.app;
  layout = now.controls;
  dress(now.colors);
  document.body.dataset.app = playing;
  document.body.classList.toggle("loading", Boolean(playing && now.loading));        // a press would do nothing yet
  $("home").hidden = !playing || !hands;
  $("what").textContent = playing && now.loading ? `${playing} is starting` : playing ? layout.name && layout.name !== playing ? `${playing}: ${layout.name}` : playing : "Pi Home";
  document.title = playing || "Pi Home";
  $("own").hidden = !playing || !now.page;
  $("own").textContent = `The page of ${playing} for this device`;
  $("own").href = `http://${location.hostname}/`;
  $("apps").hidden = Boolean(playing);
  if (!playing && $("leave").open) $("leave").close();
  $("kinds").hidden = layout.way !== "cross";
  count(now.real);
  build();
  strip();
  if (now.asking !== old.asking || now.came !== old.came || now.app !== old.app || !guests.known) guests();
}

/** The page belongs to the app that is on, and takes its colors. It is dark then, because a bright page beside a film or a game is hard on the eyes. Pi Home has its own. */
const parts = (color) => [1, 3, 5].map((at) => parseInt(color.slice(at, at + 2), 16)), mix = (one, other, much) => `rgb(${parts(one).map((part, at) => Math.round(part + (parts(other)[at] - part) * much)).join(" ")})`;
const bright = (color) => parts(color).map((part) => (part / 255) ** 2.2).reduce((sum, part, at) => sum + part * [0.213, 0.715, 0.072][at], 0);
function dress(colors) {
  const { ground = "#17171a", accent = "#5ce2de" } = colors || {}, style = document.body.style, text = JSON.stringify([playing && 1, ground, accent]);
  if (dress.last === text) return;
  dress.last = text;
  document.body.classList.toggle("inside", Boolean(playing));
  const own = playing ? { "--ground": ground, "--key": mix(ground, "#ffffff", 0.15), "--line": mix(ground, "#ffffff", 0.35), "--text": "#f6f6f8", "--soft": mix(ground, "#ffffff", 0.68), "--accent": accent, "--ring": accent, "--over": bright(accent) > 0.25 ? accent : mix(accent, "#ffffff", 0.4), "--on": bright(accent) > 0.25 ? "#101012" : "#ffffff" } : {};
  for (const name of ["--ground", "--key", "--line", "--text", "--soft", "--accent", "--ring", "--over", "--on"]) if (own[name]) style.setProperty(name, own[name]); else style.removeProperty(name);
  for (const mark of document.querySelectorAll("meta[name=theme-color]")) { mark.dataset.usual ||= mark.content; mark.content = playing ? ground : mark.dataset.usual; }
}

/** Somebody wants to come in, or has just done so. */
async function guests() {
  guests.known = true;
  const code = now.asking ? await askAgain("code").catch(() => "") : "", fresh = now.came ? await askAgain("new").catch(() => []) : [], one = fresh.find(({ id }) => !guests.seen.has(id));
  $("guest").hidden = !one && (!code || code === guests.closed || now.display && !playing);      // the picture shows it already
  $("guest-out").hidden = !one;
  $("guest").querySelector("span").textContent = one ? `Another device is in now: ${one.name || "a phone or computer"}.` : `Another device wants to come in. Its code is ${code}`;
  $("guest-out").onclick = async () => { guests.seen.add(one.id); await askAgain("out", { id: one.id }).catch(() => {}); guests(); };
  $("guest-ok").onclick = () => { if (one) guests.seen.add(one.id); else guests.closed = code; guests(); };
}
guests.seen = new Set();

const news = new EventSource("/api/news");
news.onmessage = (event) => learn(JSON.parse(event.data));

/* ---------- the bar and the menu ---------- */
$("home").onclick = () => {
  $("home").blur();
  $("leave").querySelector("h2").textContent = `Leave ${playing}?`;
  $("leave").showModal();
};
$("leave-yes").onclick = () => { $("leave").close(); askAgain("home").catch(() => {}); };
$("leave-no").onclick = () => $("leave").close();
$("menu").onclick = () => { $("menu").blur(); loose(); choices(); showLoud(askAgain("loud")); $("sheet").showModal(); $("sheet").scrollTop = 0; };
$("sheet-off").onclick = () => $("sheet").close();
for (const box of [$("sheet"), $("leave")]) box.addEventListener("click", (event) => { if (event.target === box) box.close(); });      // beside it

function choices() {
  for (const one of $("modes").children) one.setAttribute("aria-pressed", String(one.dataset.mode === mode));
  for (const one of $("kinds").querySelectorAll("button")) one.setAttribute("aria-pressed", String(one.dataset.stick === (localStorage.getItem("stick") || "no")));
  $("all").checked = every();
  $("letters").hidden = mode === "picture" || !hands || here.has("mouse") || here.has("keyboard");
  $("modes").hidden = !hands;
}
for (const one of $("modes").children) one.onclick = () => {
  const old = mode;
  chosen = one.dataset.mode === "both";
  localStorage.setItem("mode", one.dataset.mode);
  show(one.dataset.mode);
  choices();
  if ((old === "buttons") !== (mode === "buttons")) refresh();      // the video begins or ends
};
for (const one of $("kinds").querySelectorAll("button")) one.onclick = () => { localStorage.setItem("stick", one.dataset.stick); choices(); build(); };
$("all").onchange = () => { localStorage.setItem("all", $("all").checked ? "yes" : "no"); build(); };
$("letters").onclick = () => { $("sheet").close(); asksText = true; strip(); type.focus(); };
$("link").onclick = async () => {
  $("address").textContent = `${location.origin}/live.mp4?key=${await askAgain("link")}`;
  $("address").hidden = false;
};
$("invite").onclick = async () => {
  $("invited").textContent = await askAgain("invite");
  $("invited").hidden = false;
};
$("forget").onclick = async () => {
  $("sheet").close();
  await ask("forget").catch(() => {});
  localStorage.removeItem("phone");
  pair = null;
  await enterHere().catch(() => fail(SILENT));
};
$("retry").onclick = () => refresh();
$("only").onclick = () => { localStorage.setItem("mode", "buttons"); refresh(); };
$("apps").href = `http://${location.hostname}/?apps`;

/* ---------- the room on the glass ---------- */
/* What lies where is decided in pad.js, see "share". */
const lying = matchMedia("(orientation: landscape)"), alone = matchMedia("(display-mode: standalone), (display-mode: fullscreen)");
function lie() {
  $("full").hidden = !document.documentElement.requestFullscreen || alone.matches && !document.fullscreenElement;
  $("stand").hidden = !/iPhone|iPad/.test(whoAmI()) || alone.matches || navigator.standalone === true;
  build();
  arrange();
  stay();
}
lying.addEventListener("change", () => { lie(); peek(6000); });
document.addEventListener("fullscreenchange", lie);
$("full").onclick = () => {
  $("full").blur();
  if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen({ navigationUI: "hide" }).catch(() => {});
};

/* On its side, the bar would lie on the picture, where games show the points. So it goes away and leaves a small line at the edge. Touching that brings it back. */
let going = 0, due = 0;         // due: when it goes
function peek(milliseconds = 3000) {
  document.body.classList.remove("away");
  clearTimeout(going);
  due = Date.now() + milliseconds;
  going = setTimeout(() => {
    if (document.querySelector("dialog[open]")) { peek(); return; }
    document.body.classList.add("away");
    if (!document.body.classList.contains("over") || !playing || !hands || localStorage.getItem("edge")) return;
    localStorage.setItem("edge", "told");
    hint(BEHIND, 8000);
  }, milliseconds);
}
/* Whoever plays has seen it. */
pad.addEventListener("pointerdown", () => { if (due - Date.now() > 1000) peek(1000); }, { capture: true, passive: true });
$("edge").onclick = () => { $("edge").blur(); if ($("line").textContent === BEHIND) hint("", 0); peek(); };
$("tools").addEventListener("pointerdown", () => peek(), { capture: true, passive: true });
document.addEventListener("pointermove", (event) => { if (event.pointerType === "mouse" && event.clientY < 60) peek(); }, { passive: true });
for (const what of ["gesturestart", "dblclick"]) document.addEventListener(what, (event) => { if (!$("look").hidden) event.preventDefault(); }, { passive: false });      // an iPhone would zoom

/* A page that nobody sees needs no video. */
document.addEventListener("visibilitychange", () => { if (document.hidden) { close(); deaf(); loose(); } else if (!$("look").hidden) refresh(); });
(location.hash.length > 1 ? scanned(location.hash.slice(1)) : Promise.resolve()).catch(() => {}).then(refresh);
