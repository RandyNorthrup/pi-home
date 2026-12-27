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
  button.onclick = () => { shown = app.id; show(shop); open("one"); act(); };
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
  $("shelf-room").hidden = !now.lacking;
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
  put("cost", ["get", "update"].includes(app.state) ? app.cost || "Looking how much room it takes \u2026" : "");
  $("cost").classList.toggle("bad", Boolean(app.lacking));
  $("room").hidden = !app.lacking;
  $("get").hidden = !["get", "update"].includes(app.state) || Boolean(app.lacking);
  $("get").textContent = app.state === "update" ? `Update to ${app.version}` : "Get";
  $("remove").hidden = !app.mine || app.home || app.state === "busy";
  put("sure-goes", app.goes || "");
  $("data-text").textContent = `Delete what it remembers as well, such as settings and saves${app.data ? ` (${size(app.data)})` : ""}: ${app.places}`;
}

async function refresh(what = "shop", data = {}) {
  show(await ask(what, { ...(what === "shop" && shown ? { id: shown, going: !$("sure").hidden } : {}), ...data }));
  if (!$("enter").hidden) { open("shelf"); arrive(); }
}

/** The page about the storage leads here: /store#uninstall/arcade */
function arrive() {
  const [what, id] = location.hash.slice(1).split("/");
  history.replaceState(null, "", "/store");
  if (what !== "uninstall" || !shop.apps.some((app) => app.id === id && app.mine && !app.home)) return;
  shown = id;
  show(shop);
  $("remove").onclick();
}

const act = (what, data) => refresh(what, data).catch(lost).then(() => again());
$("get").onclick = () => act("get", { ids: [shown] });
$("all").onclick = () => act("get", { ids: shop.apps.filter((app) => app.state === "update").map((app) => app.id) });
$("look").onclick = () => act("check");
$("back").onclick = () => { shown = ""; open("shelf"); };
$("remove").onclick = () => {
  const app = shop.apps.find((one) => one.id === shown);
  put("sure-title", `Uninstall ${app.name}?`);
  put("sure-text", app.losses);
  $("data-label").hidden = !app.places;
  $("data").checked = false;
  open("sure");
  act();
};
$("sure-no").onclick = () => open("one");
$("sure-go").onclick = () => { open("shelf"); act("remove", { id: shown, data: $("data").checked, packages: !$("sure-goes").hidden }); };

function lost(reason) {
  if (reason instanceof Outside) { enter(); return; }
  for (const say of document.querySelectorAll(".say")) {
    say.textContent = last = reason instanceof No ? reason.message : "No connection to the Raspberry Pi. This page keeps trying.";
    say.classList.add("bad");
  }
}

const again = keep(async () => { if (line && $("enter").hidden) await refresh().catch(lost); }, () => (shop?.doing || shop?.looking || !$("sure").hidden || $("one").hidden === false && $("cost").textContent.startsWith("Looking") ? 1500 : 4000));     // a download is worth looking at
if (line) refresh().then(() => { open("shelf"); arrive(); }).catch((reason) => { if (reason instanceof Outside) enter(); else { open("shelf"); lost(reason); } });
else enter();
