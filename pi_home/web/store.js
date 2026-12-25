"use strict";

let shop = null, shown = "", last = "";     // shown: the app that somebody reads about. last: the news that this page knows
const put = (id, text) => { $(id).textContent = text; $(id).hidden = !text; };
const size = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`);
const WORDS = { get: "Get", update: "Update", installed: "Installed", own: "Own copy", busy: "One moment" };

function row(app, picture) {
  const button = document.createElement("button"), name = document.createElement("b"), how = document.createElement("span"), words = document.createElement("div");
  button.type = "button";
  button.className = "row app";
  if (picture) {
    const image = new Image();
    image.src = `/store/${app.id}.jpg`;
    image.alt = "";
    image.onerror = () => image.remove();
    button.append(image);
  }
  name.textContent = app.name;
  words.append(name);
  if (picture && app.about) {
    const about = document.createElement("small");
    about.textContent = app.about;
    words.append(about);
  }
  how.textContent = picture ? WORDS[app.state] : app.state === "update" ? `${app.here || "older"} \u2192 ${app.version}` : app.here || WORDS[app.state];
  how.className = app.state;
  button.append(words, how);
  button.onclick = () => { shown = app.id; show(shop); open("one"); };
  return button;
}

function show(now) {
  const lists = (from) => JSON.stringify(from && from.apps);
  if (!shop || lists(shop) !== lists(now)) {
    $("offers").replaceChildren(...now.apps.filter((app) => app.offered && !app.home).map((app) => row(app, true)));
    $("mine").replaceChildren(...now.apps.filter((app) => app.mine).map((app) => row(app, false)));
  }
  shop = now;
  const updates = now.apps.filter((app) => app.state === "update");
  $("all").hidden = !updates.length;
  $("look").textContent = now.looking ? "Looking \u2026" : "Look for updates";
  for (const work of document.querySelectorAll(".work")) {
    work.hidden = !now.doing;
    work.querySelector("p").textContent = now.doing;
    const bar = work.querySelector("progress");
    if (now.share >= 0) bar.value = now.share; else bar.removeAttribute("value");
  }
  if (now.last !== last) {
    last = now.last;
    for (const say of document.querySelectorAll(".say")) { say.textContent = last; say.classList.toggle("bad", !now.good); }
  }
  for (const say of document.querySelectorAll(".say")) say.hidden = Boolean(now.doing);  // old news
  const app = now.apps.find((one) => one.id === shown);
  if (!app) { if (!$("one").hidden || !$("sure").hidden) open("shelf"); return; }
  if (app.offered) $("picture").src = `/store/${app.id}.jpg`;
  $("picture").hidden = !app.offered || app.home;
  put("name", app.name);
  put("facts", [app.version && `Version ${app.version}`, app.size && size(app.size), app.state === "update" && app.here && `${app.here} is installed`].filter(Boolean).join(" \u00b7 "));
  put("more", app.state === "own" ? "This copy has not come from the Pi Store. So it is never updated from there." : app.more || app.about);
  put("needs", app.needs && `Good to have: ${app.needs}`);
  $("get").hidden = !["get", "update"].includes(app.state);
  $("get").textContent = app.state === "update" ? `Update to ${app.version}` : "Get";
  $("remove").hidden = !app.mine || app.home || app.state === "busy";
}

async function refresh(what = "shop", data = {}) {
  show(await ask(what, data));
  if (!$("enter").hidden) open("shelf");
}

const act = (what, data) => refresh(what, data).catch(lost);
$("get").onclick = () => act("get", { ids: [shown] });
$("all").onclick = () => act("get", { ids: shop.apps.filter((app) => app.state === "update").map((app) => app.id) });
$("look").onclick = () => act("check");
$("back").onclick = () => { shown = ""; open("shelf"); };
$("remove").onclick = () => {
  const app = shop.apps.find((one) => one.id === shown);
  put("sure-title", `Uninstall ${app.name}?`);
  put("sure-text", app.offered ? "You can get it again in the Pi Store." : "It is not in the Pi Store, so it does not come back from there.");
  $("data-label").hidden = !app.data;
  $("data").checked = false;
  $("data-text").textContent = `Delete its settings as well (${size(app.data)})`;
  open("sure");
};
$("sure-no").onclick = () => open("one");
$("sure-go").onclick = () => { open("shelf"); act("remove", { id: shown, data: $("data").checked }); };

function lost(reason) {
  if (reason instanceof Outside) { enter(); return; }
  for (const say of document.querySelectorAll(".say")) {
    say.textContent = last = reason instanceof No ? reason.message : "No connection to the Raspberry Pi. This page keeps trying.";
    say.classList.add("bad");
  }
}

setInterval(() => { if (line && $("enter").hidden && !document.hidden) refresh().catch(lost); }, 1500);
if (line) refresh().then(() => open("shelf")).catch((reason) => { if (reason instanceof Outside) enter(); else { open("shelf"); lost(reason); } });
else enter();
