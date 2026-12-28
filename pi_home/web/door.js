"use strict";

/* What the pages have in common that change something: the code on the display, and
   sealed messages. A page loads this first and has a function "refresh" of its own. */

const $ = (id) => document.getElementById(id);

/* ---------- sealed messages (see seal.py) ---------- */
const toText = (bytes) => btoa(String.fromCharCode(...bytes));
const toBytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
const encoder = new TextEncoder(), decoder = new TextDecoder();
let line = null;          // { session, shared, count } once the code has been right

function seal(shared, value) {
  const nonce = nacl.randomBytes(24), box = nacl.box.after(encoder.encode(JSON.stringify(value)), nonce, shared);
  const out = new Uint8Array(24 + box.length);
  out.set(nonce);
  out.set(box, 24);
  return toText(out);
}

function unseal(shared, text) {
  const bytes = toBytes(text), clear = nacl.box.open.after(bytes.subarray(24), bytes.subarray(0, 24), shared);
  if (!clear) throw new Error("not from the Raspberry Pi");
  return JSON.parse(decoder.decode(clear));
}

const remember = () => (line ? sessionStorage.setItem("network", JSON.stringify({ ...line, shared: toText(line.shared) })) : sessionStorage.removeItem("network"));
try {
  const kept = JSON.parse(sessionStorage.getItem("network"));
  if (kept) line = { ...kept, shared: toBytes(kept.shared) };
} catch { /* it starts anew */ }

const send = (path, data) => fetch(path, { method: "POST", cache: "no-store", headers: { "Content-Type": "application/json", "X-Pi-Home": "1" }, body: JSON.stringify(data) });

/* ---------- talking to the Raspberry Pi ---------- */
class No extends Error {}         // the text is for the person at this page
class Outside extends Error {}    // the code is needed again
class Away extends Error {}       // nobody answers

let queue = Promise.resolve();    // one question after the other, because they are counted
function ask(what, data = {}) {
  const answer = queue.then(() => askNow(what, data));
  queue = answer.catch(() => {});
  return answer;
}

async function askNow(what, data) {
  if (!line) throw new Outside();
  const count = line.count = line.count + 1;
  remember();
  const answer = await send("/api/do", { session: line.session, sealed: seal(line.shared, { count, do: what, with: data }) }).catch(() => { throw new Away(); });
  if (!answer.ok) {
    await stillHere();
    line = null;
    remember();
    document.querySelector("#code-form .hint").textContent = "Pi Home has started again, or nobody has used this page for an hour. So it needs a new code from the display.";
    throw new Outside();
  }
  const reply = unseal(line.shared, (await answer.json()).sealed);
  if (reply.to !== count) throw new No("That did not work. Please try again.");
  if (reply.value.error) throw new No(reply.value.error);
  return reply.value.value;
}

/** While an app is on, it has the page at this address. */
async function stillHere() {
  const answer = await fetch("/api/hello", { cache: "no-store" }).catch(() => { throw new Away(); });
  if (answer.status === 404) {
    location.replace("/?apps");
    await new Promise(() => {});
  }
  return answer.json();
}

/** Do this again and again, but only while somebody sees the page: a phone in a pocket asks for nothing. ``pause`` tells for how many milliseconds to wait after each time. It gives back what counts that time anew, for when something has just begun. */
function keep(work, pause) {
  let timer = 0;
  const later = () => { clearTimeout(timer); if (!document.hidden) timer = setTimeout(turn, pause()); };
  const turn = () => work().then(later, later);
  document.addEventListener("visibilitychange", () => { clearTimeout(timer); if (!document.hidden) turn(); });
  later();
  return later;
}

/* ---------- the parts of a page ---------- */
function open(name) {
  for (const part of document.querySelectorAll("main > section")) part.hidden = part.id !== name;
  scrollTo(0, 0);
}

async function attempt(work, place) {
  const error = place.querySelector(".error"), button = place.querySelector(".go:not([hidden])");
  error.textContent = "";
  button.disabled = true;
  try {
    await work();
  } catch (reason) {
    if (reason instanceof Outside) await enter();
    else error.textContent = reason instanceof No ? reason.message : "The Raspberry Pi does not answer. Is this phone in the same network?";
  } finally {
    button.disabled = false;
  }
}

async function enter() {
  line = null;
  remember();
  let hello = {};
  try { hello = await stillHere(); } catch { /* the first press of a button will say so */ }
  if (hello.free && Date.now() - freed > 5000) {
    freed = Date.now();
    try {
      await comeInFree();
      await refresh();
      return;
    } catch { /* then with the code */ }
  }
  asked(Boolean(hello.shown));
  open("enter");
}

let freed = 0;

/** There is no display that could show a code, and this phone is one that needs none. */
async function comeInFree() {
  const answer = await send("/api/code", {}), { code } = await answer.json();
  if (!code) throw new No("There is a display again.");
  await comeIn(code);
  if (typeof keepMe === "function") await keepMe();
}

function asked(shown) {
  $("show-code").hidden = shown;
  $("code-label").hidden = $("code-go").hidden = !shown;
  if (shown) $("code").focus();
}

$("show-code").onclick = () => attempt(async () => {
  const answer = await send("/api/code", {}).catch(() => { throw new Away(); });
  if (!answer.ok) await stillHere();
  const { code } = await answer.json();
  if (code) { await comeIn(code); await refresh(); return; }
  asked(true);
}, $("code-form"));

/** Somebody has typed the code, or it was in the picture on the display that a phone has scanned. */
async function comeIn(code) {
  const hello = await stillHere(), own = typeof ownKeys === "function" ? ownKeys() : nacl.box.keyPair(), shared = nacl.box.before(toBytes(hello.key), own.secretKey);
  const answer = await send("/api/enter", { key: toText(own.publicKey), sealed: seal(shared, { code }) }).catch(() => { throw new Away(); });
  if (!answer.ok) {
    if (!(await stillHere()).shown) asked(false);
    throw new No("This is not the code on the display. Please look again.");
  }
  const reply = await answer.json();
  if (!unseal(shared, reply.sealed).ok) throw new No("That did not work. Please try again.");
  line = { session: reply.session, shared, count: 0 };
  remember();
}

$("code-form").onsubmit = (event) => {
  event.preventDefault();
  attempt(async () => {
    const code = $("code").value.replace(/\s/g, "").toUpperCase();
    if (code.length !== 6) throw new No("The code has six letters and digits.");
    await comeIn(code);
    $("code").value = "";
    await refresh();
  }, $("code-form"));
};
