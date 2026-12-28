"use strict";

const LONG = 120000, HOPE = 30000;      // milliseconds that a search takes at most, because Wi-Fi and Bluetooth share an antenna, and that "doing" is believed
let state = null, shown = "";           // shown: the device that somebody reads about
let until = 0;                          // when the search ends
let doing = "", since = 0;              // what this page has asked for, and when
let trouble = "";                       // why that was not possible
const put = (id, text) => { $(id).textContent = text; $(id).hidden = !text; };
const finding = () => Date.now() < until;
const plays = (device) => device.connected && device.kind === "Speaker or headphones";
const how = (device) => (!device.connected ? "Not connected" : device.battery === null ? "Connected" : `Connected, ${device.battery}%`);

function row(device) {
  const button = document.createElement("button"), words = document.createElement("div"), name = document.createElement("b"), kind = document.createElement("small"), now = document.createElement("span");
  button.type = "button";
  button.className = "row app";
  name.textContent = device.name;
  kind.textContent = device.kind || (device.paired ? "" : device.other ? "Unknown" : "New");
  now.textContent = device.paired ? how(device) : "Pair";
  now.className = !device.paired ? "get" : device.connected ? "" : "off";
  words.append(name, kind);
  button.append(words, now);
  button.onclick = device.paired ? () => { shown = device.id; show(state); open("one"); } : () => act("pair", device);
  return button;
}

function show(now) {
  const before = state, lists = (from) => JSON.stringify(from && from.devices);
  state = now;
  if (before?.busy.startsWith("Pairing") && !now.busy && now.good) until = 0;     // it has what it has looked for
  if (now.quiet) until = 0;       // sound goes to headphones. Whoever wants to look for more anyway says so again
  if (lists(before) !== lists(now)) {
    $("paired").replaceChildren(...now.devices.filter((device) => device.paired).map(row));
    $("found").replaceChildren(...now.devices.filter((device) => !device.paired && !device.other).map(row));
    $("others").replaceChildren(...now.devices.filter((device) => device.other).map(row));
    $("more").hidden = !$("others").children.length;
    $("more-title").textContent = `Other devices nearby (${$("others").children.length})`;
    doing = "";
  }
  if (now.busy || now.note || Date.now() - since > HOPE) doing = "";
  put("say", now.busy ? `${now.busy} \u2026` : trouble || doing || now.note);
  $("say").className = now.busy || doing || (now.good && !trouble) ? "" : "bad";
  $("cancel").hidden = !now.busy || Boolean(now.question);
  $("question").hidden = !now.question;
  $("question-code").textContent = `${now.question.slice(0, 3)} ${now.question.slice(3)}`;
  $("typing").hidden = !now.typing;
  $("typing-code").textContent = now.typing;
  $("none").hidden = now.devices.some((device) => device.paired);
  put("look-note", finding() && !now.busy ? `Looking for devices \u2026 Hold the pairing button of yours.${now.devices.some(plays) ? " The sound can stutter meanwhile." : ""}` : "");
  $("find").textContent = finding() ? "Stop looking" : "Look for new devices";
  $("find").className = finding() ? "plain" : "go";
  $("find").hidden = Boolean(now.busy);         // the search pauses meanwhile
  for (const button of document.querySelectorAll("#found button, #others button, #connect, #forget")) button.disabled = Boolean(now.busy);
  if (now.question && $("near").hidden && $("enter").hidden) open("near");
  const device = now.devices.find((one) => one.id === shown && one.paired);
  if (!device) { if (!$("one").hidden || !$("sure").hidden) open("near"); return; }
  put("name", device.name);
  put("facts", [device.kind, how(device)].filter(Boolean).join(" \u00b7 "));
  const sound = device.kind === "Speaker or headphones";
  $("itself").hidden = device.connected || !(sound || device.kind === "Controller");
  $("late").hidden = $("test").hidden = !plays(device);
  $("connect").textContent = device.connected ? "Disconnect" : "Connect";
  $("connect").className = plays(device) ? "plain" : "go";
  $("sure-title").textContent = `Forget ${device.name}?`;
}

async function refresh(what = "devices", data = {}) {
  show(await ask(what, { ...data, find: finding() }));
  if (!$("enter").hidden) open("near");
}

const SAYS = { disconnect: "Disconnecting", unpair: "Forgetting" };     // the Raspberry Pi says the rest itself
function act(what, device, data = {}) {
  trouble = "";
  doing = SAYS[what] ? `${SAYS[what]} ${device.name} \u2026` : "";
  since = Date.now();
  open("near");
  return refresh(what, device ? { id: device.id, ...data } : data).catch(lost);
}

const chosen = () => state.devices.find((one) => one.id === shown);
$("connect").onclick = () => act(chosen().connected ? "disconnect" : "connect", chosen());
$("test").onclick = () => ask("test", { id: chosen().id }).catch(lost);
$("forget").onclick = () => open("sure");
$("sure-go").onclick = () => act("unpair", chosen());
$("sure-no").onclick = () => open("one");
$("back").onclick = () => { shown = ""; open("near"); };
$("cancel").onclick = () => act("cancel");
$("yes").onclick = () => act("answer", null, { code: state.question, yes: true });
$("no").onclick = () => act("answer", null, { code: state.question, yes: false });
$("find").onclick = () => {
  until = finding() ? 0 : Date.now() + LONG;
  trouble = "";
  refresh("devices", { seek: finding() }).catch(lost);
};

function lost(reason) {
  if (reason instanceof Outside) { until = 0; enter(); return; }
  doing = "";
  trouble = reason instanceof No ? reason.message : "";
  put("say", trouble || "No connection to the Raspberry Pi. This page keeps trying.");
  $("say").className = "bad";
}

// The search ends a few seconds after the last question of a page. So it has to ask often, and only while somebody sees it.
keep(async () => { if (line && $("enter").hidden) await refresh().catch(lost); }, () => (finding() || state?.busy ? 1000 : 2000));
if (line) refresh().then(() => open("near")).catch((reason) => { if (reason instanceof Outside) enter(); else { open("near"); lost(reason); } });
else enter();
