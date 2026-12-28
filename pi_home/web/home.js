"use strict";

const box = document.getElementById("apps");
const note = document.getElementById("note");
let apps = "";
let leaving = false, looking = false;

const send = (path, data) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Pi-Home": "1" }, body: JSON.stringify(data) });
const wait = (milliseconds) => new Promise((done) => setTimeout(done, milliseconds));

function show(list) {
  box.replaceChildren(...list.map((app, number) => {
    const button = document.createElement("button"), image = new Image(), name = document.createElement("b"), about = document.createElement("span");
    image.src = `/cover/${number}.jpg`;
    image.alt = "";
    name.textContent = app.name;
    about.textContent = app.about;
    button.append(image, name, about);
    button.onclick = () => start(app, button);
    return button;
  }));
  note.textContent = list.length ? "" : "No apps are installed yet. There are some in the Pi Store.";
}

async function start(app, button) {
  if (leaving) return;
  const answer = await send("/api/start", { id: app.id }).catch(() => null);
  if (!answer || !answer.ok) { note.textContent = "That did not work. Is this phone still in the Wi-Fi?"; return; }
  button.classList.add("on");
  follow(app.name);
}

// The app has a page of its own at the same address. It takes a moment to appear.
async function follow(name) {
  leaving = true;
  box.classList.add("busy");
  note.textContent = `${name} starts. This page follows.`;
  for (;;) {
    await wait(1200);
    if (document.hidden) continue;
    const answer = await fetch("/api/apps", { cache: "no-store" }).catch(() => null);
    if (answer && !answer.ok) { location.replace("/"); return; }
    if (answer && !(await answer.json()).starting) { location.reload(); return; }
  }
}

/** A page that nobody sees asks for nothing. */
async function look() {
  if (leaving || looking || document.hidden) return;
  looking = true;
  const answer = await fetch("/api/apps", { cache: "no-store" }).catch(() => null);
  looking = false;
  if (leaving) return;
  if (!answer) { note.textContent = "No connection. Is this phone still in the Wi-Fi?"; return; }
  if (!answer.ok) { location.replace("/"); return; }  // an app has been started at the Raspberry Pi
  const state = await answer.json();
  if (state.starting) { follow(state.starting); return; }
  if (state.watch && !state.display && location.search !== "?apps") { location.replace("/watch"); return; }      // there is nothing else to look at
  document.getElementById("network").hidden = !state.network;
  document.getElementById("bluetooth").hidden = !state.bluetooth;
  document.getElementById("sound").hidden = !state.sound;
  document.getElementById("store").hidden = !state.store;
  document.getElementById("files").hidden = !state.files;
  document.getElementById("storage").hidden = !state.storage;
  document.getElementById("storage").textContent = state.room ? `Storage: ${state.room[0].toLowerCase()}${state.room.slice(1)}` : "Storage";
  document.getElementById("watch").hidden = !state.watch;
  showWeak(state.supply);
  if (JSON.stringify(state.apps) !== apps) { apps = JSON.stringify(state.apps); show(state.apps); }
}

send("/api/clock", { now: Date.now() - new Date().getTimezoneOffset() * 60000 }).catch(() => {});
look();
setInterval(look, 2500);
document.addEventListener("visibilitychange", look);
