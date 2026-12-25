"use strict";

let state = null, chosen = null, going = "";     // going: what this phone waits for while it has lost the Raspberry Pi

/* ---------- how things are ---------- */
const CABLE = { off: "Not plugged in", waiting: "Waiting for an address", direct: "Without a router", on: "Connected" };
const put = (id, text) => { $(id).textContent = text; };

function row(place) {
  const button = document.createElement("button"), name = document.createElement("b"), how = document.createElement("span"), bars = document.createElement("span");
  button.type = "button";
  button.className = "row";
  name.textContent = place.name;
  how.textContent = place.joined ? "Connected" : place.saved ? "Saved" : place.lock === "other" ? "Needs a login" : "";
  bars.className = "bars";
  bars.dataset.n = Math.max(1, Math.ceil(place.signal / 25));
  bars.append(...Array.from({ length: 4 }, () => document.createElement("i")));
  button.append(name, how);
  if (place.lock) {
    const lock = document.createElement("i");
    lock.className = "lock";
    button.append(lock);
  }
  button.append(bars);
  button.onclick = () => choose(place);
  return button;
}

function show(now) {
  const before = state;
  state = now;
  $("cable").hidden = $("cable-label").hidden = !now.cable;
  put("cable", [CABLE[now.cable], now.cableAddress].filter(Boolean).join(", "));
  put("wifi", now.wifi ? [now.wifi, now.wifiAddress].filter(Boolean).join(", ") : now.radios ? "Not connected" : "None");
  put("hotspot", now.hotspot ? `On, ${now.name}` : "Off");
  put("say", now.busy ? `${now.busy} …` : now.note);
  $("say").className = now.good || now.busy ? "" : "bad";
  put("limit", now.limit);
  $("limit").hidden = !now.limit || now.note.includes(now.limit);
  put("look-note", now.places.length ? (now.canLook ? "" : "This list is from before the hotspot came on.") : now.canLook ? "Looking for Wi-Fis …" : "The hotspot has to pause for a moment to look for them.");
  $("pause").hidden = now.canLook;
  if (!before || JSON.stringify(before.places) !== JSON.stringify(now.places)) {
    const sorted = [...now.places].sort((a, b) => b.joined - a.joined || b.saved - a.saved || b.signal - a.signal);
    $("places").replaceChildren(...sorted.map(row));
  }
  document.querySelectorAll("#how input").forEach((input) => { input.checked = input.value === now.how; });
}

async function refresh(what = "look", data = {}) {
  show(await ask(what, data));
  if ($("enter").hidden === false || going) open("state");
  going = "";
}

/** What happens to this phone if the Raspberry Pi joins a Wi-Fi. */
function warning(name) {
  if (state.here === "hotspot" && state.radios < 2) return `The hotspot goes off while the Raspberry Pi joins, so this phone loses it for a moment. The display says how it went. Then put this phone into ${name} as well.`;
  if (state.here === "network" && state.wifi && state.wifi !== name && state.cable !== "on") return `The Raspberry Pi leaves ${state.wifi}. Put this phone into ${name} as well afterwards.`;
  return "";
}

function choose(place) {
  chosen = place;
  const fresh = !place, open_ = place && !place.lock, no = place && place.lock === "other";
  put("join-title", place ? place.name : "Another Wi-Fi");
  $("name-label").hidden = !fresh;
  $("password-label").hidden = $("show-label").hidden = Boolean(open_ || no || place?.joined);
  $("password").value = $("name").value = "";
  $("password").placeholder = place?.saved ? "Leave empty to use the saved one" : fresh ? "Empty if it has none" : "";
  $("join-go").hidden = Boolean(no || place?.joined);
  $("forget").hidden = !place?.saved && !place?.joined;
  const hint = no ? "It wants a user name or an old kind of key. Pi Home cannot do that." : place?.joined ? "" : warning(place ? place.name : "the same Wi-Fi");
  put("join-hint", hint);
  $("join-hint").hidden = !hint;
  $("join-form").querySelector(".error").textContent = "";
  open("join");
}

$("join-form").onsubmit = (event) => {
  event.preventDefault();
  attempt(async () => {
    const ssid = chosen ? chosen.ssid : $("name").value, password = $("password").value, name = chosen ? chosen.name : ssid;
    if (!ssid.trim()) throw new No("Please type the name of the Wi-Fi.");
    if (chosen?.lock && !chosen.saved && !password) throw new No("Please type the password.");
    if (password && password.length < 8) throw new No("The password of a Wi-Fi has at least 8 characters.");
    const leaves = warning(name);
    show(await ask("join", { ssid, password, hidden: !chosen }));
    going = leaves ? name : "";
    $("password").value = "";
    open("state");
  }, $("join-form"));
};

$("forget").onclick = () => attempt(async () => { show(await ask("forget", { ssid: chosen.ssid })); open("state"); }, $("join-form"));
$("cancel").onclick = $("sure-no").onclick = () => { if (state) show(state); open("state"); };
$("another").onclick = () => choose(null);
$("show").onchange = () => { $("password").type = $("show").checked ? "text" : "password"; };

function sure(title, text, act) {
  put("sure-title", title);
  put("sure-text", text);
  $("sure-go").onclick = () => { open("state"); act(); };
  open("sure");
}

$("pause").onclick = () => sure("Look around again", state.here === "hotspot" ? "The hotspot goes off for some seconds. This phone usually comes back by itself. If not, join it again." : "The hotspot goes off for some seconds.",
  () => { going = "the hotspot"; refresh("look", { pause: true }).catch(lost); });

$("how").onchange = (event) => {
  const how = event.target.value, set = () => refresh("hotspot", { how }).catch(lost);
  if (state.here === "hotspot" && how === "never") sure("Turn the hotspot off", "This phone is in the hotspot and loses this page.", set);
  else if (state.here === "network" && how === "always" && state.radios < 2 && state.wifi && state.cable !== "on") sure("Turn the hotspot on", `Some Raspberry Pis cannot do both at the same time. If this one cannot, it leaves ${state.wifi}, and this phone has to join the hotspot.`, set);
  else set();
};

function lost(reason) {
  if (reason instanceof Outside) { enter(); return; }
  if (!$("state").hidden) {
    put("say", going && going !== "the hotspot" ? `No connection. If the display says that it worked, put this phone into ${going}.` : "No connection to the Raspberry Pi. This page keeps trying.");
    $("say").className = going ? "" : "bad";
  }
}

setInterval(() => { if (line && !$("state").hidden && !document.hidden) refresh().catch(lost); }, 2500);
if (line) refresh().then(() => open("state")).catch((reason) => { if (reason instanceof Outside) enter(); else { open("state"); lost(reason); } });
else enter();
