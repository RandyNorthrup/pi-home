"use strict";

/* The sound of the Raspberry Pi at this phone, tablet or computer. It comes as it is, in small
   pieces, and each of them plays right after the one before. Nothing comes while it is quiet. */

const TIMES = 48000, SOON = 0.1, PILE = 0.3;       // samples a second, and in seconds: the least that waits its turn, and what is too much on top of that
let context = null;                                // what plays. There is only one, because each new one would need another touch
let ear = null, loudly = false;                    // ear: { cancel, next }, while this page listens

/** The picture comes a little late, so the sound waits as long. */
function behind() {
  const parts = video.buffered;
  return Math.max(SOON, Math.min(1, parts.length && !video.paused ? parts.end(parts.length - 1) - video.currentTime : 0));
}

function piece(own, bytes) {
  const sides = new Int16Array(bytes.buffer), sound = context.createBuffer(2, sides.length / 2, TIMES), player = context.createBufferSource();
  for (const side of [0, 1]) {
    const samples = sound.getChannelData(side);
    for (let i = 0; i < samples.length; i += 1) samples[i] = sides[i * 2 + side] / 32768;
  }
  const now = context.currentTime, goal = now + behind();
  if (own.next < now + 0.01) own.next = goal;                  // it was quiet, or the network was slow
  else if (own.next > goal + PILE) return;                     // too much has piled up
  player.buffer = sound;
  player.playbackRate.value = own.next > goal + 0.06 ? 1.01 : own.next < goal - 0.03 ? 0.99 : 1;      // nobody hears this
  player.connect(context.destination);
  player.start(own.next);
  own.next += sound.duration / player.playbackRate.value;
  own.played += 1;
}

async function receive(own) {
  const { ticket } = await askAgain("look"), answer = await fetch(`/live.pcm?ticket=${encodeURIComponent(ticket)}`, { cache: "no-store", signal: own.cancel.signal });
  if (!answer.ok) throw new Error((await answer.json()).error);
  const reader = answer.body.getReader();
  let rest = new Uint8Array(0);
  for (;;) {
    const { done: over, value } = await reader.read();
    if (over) return;
    const both = new Uint8Array(rest.length + value.length), whole = both.length - both.length % 4;
    both.set(rest);
    both.set(value, rest.length);
    if (whole && context.state === "running") piece(own, both.slice(0, whole));
    rest = both.slice(whole);
  }
}

async function hear() {
  const Context = self.AudioContext || self.webkitAudioContext;
  if (ear || !Context) return;
  if (navigator.audioSession) navigator.audioSession.type = "playback";      // an iPhone would be silent otherwise while its bell is off
  if (!context) {
    context = new Context({ sampleRate: TIMES, latencyHint: "interactive" });
    context.onstatechange = sayHeard;
  }
  const own = ear = { cancel: new AbortController(), next: 0, played: 0 };
  context.resume().catch(() => {});
  sayHeard();
  while (ear === own) {
    await receive(own).catch((reason) => { if (ear === own) console.info(reason); });
    if (ear === own) await wait(2000);
  }
}

function deaf() {
  ear?.cancel.abort();
  ear = null;
  context?.suspend().catch(() => {});
  sayHeard();
}

/** Browsers only play something after somebody has touched the page. Until then, the button says so. */
function sayHeard() {
  const waits = loudly && context?.state !== "running", there = Boolean(self.AudioContext || self.webkitAudioContext);
  $("hear").hidden = !there || mode === "buttons";
  $("hear").setAttribute("aria-pressed", String(loudly));
  $("hear").setAttribute("aria-label", waits ? "Touch for sound" : `The sound of this ${thisDevice()} is ${loudly ? "on" : "off"}`);
  $("hear").querySelector("span").textContent = waits ? "Touch for sound" : thisDevice().replace(/^[cpt]/, (letter) => letter.toUpperCase());
  $("hear").classList.toggle("waits", waits);
}

/** The sound is on until somebody turns it off here. */
function startHearing() {
  loudly = localStorage.getItem("sound") !== "no" && mode !== "buttons";
  if (loudly) hear();
  sayHeard();
  showLoud(askAgain("loud"));
}

$("hear").onclick = () => {
  const silent = loudly && Date.now() - woken > 700 && context?.state !== "running";
  $("hear").blur();
  if (!silent && Date.now() - woken > 700) loudly = !loudly;      // the touch that has just begun the sound does not end it
  localStorage.setItem("sound", loudly ? "yes" : "no");
  if (loudly) { hear(); context?.resume(); } else deaf();
  sayHeard();
  hint(loudly ? `The sound of this ${thisDevice()} is on.` : `The sound of this ${thisDevice()} is off. In the room it goes on as before.`, 5000);
};
let woken = 0;
for (const touch of ["pointerup", "touchend", "keydown"]) addEventListener(touch, () => { if (loudly && ear && context.state !== "running") { woken = Date.now(); context.resume().catch(() => {}); } }, { capture: true });

/* ---------- how loud the Raspberry Pi is itself ---------- */
const slider = $("loud").querySelector("input");
let moving = 0;
async function showLoud(answer) {
  try {
    const { level, there, outputs = [], chosen, line } = await answer, list = JSON.stringify([outputs, chosen, line]);
    $("loud").hidden = !there;
    $("outs").hidden = !there || outputs.length < 2 && !line;
    if (showLoud.last !== list) {
      showLoud.last = list;
      $("where").replaceChildren(...[{ node: "", name: "Automatic (TV)" }, ...outputs].map(({ node, name }) => {
        const one = document.createElement("button");
        one.type = "button";
        one.textContent = name;
        one.setAttribute("aria-pressed", String(node === chosen));
        one.onclick = () => showLoud(askAgain("loud", { output: node }));
        return one;
      }));
      $("outs-line").textContent = line || "";
      $("outs-line").hidden = !line;
    }
    if (Date.now() < moving) return;
    slider.value = level;
    $("loud").querySelector("output").textContent = level ? `${level} %` : "silent";
  } catch { /* an older Pi Home, or it has just gone */ }
}
slider.oninput = () => {
  moving = Date.now() + 600;
  $("loud").querySelector("output").textContent = Number(slider.value) ? `${slider.value} %` : "silent";
  clearTimeout(slider.timer);
  slider.timer = setTimeout(() => showLoud(askAgain("loud", { level: Number(slider.value) })), 120);
};
