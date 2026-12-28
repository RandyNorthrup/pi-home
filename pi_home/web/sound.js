"use strict";

let shown = "", moving = 0;         // the list as it is on the page, and until when somebody moves the volume

function row(output, chosen) {
  const button = document.createElement("button"), name = document.createElement("b"), now = document.createElement("span");
  button.type = "button";
  button.className = "row";
  button.setAttribute("aria-pressed", String(output.node === chosen));
  name.textContent = output.name;
  now.textContent = output.node === chosen ? "Chosen" : "";
  button.append(name, now);
  button.onclick = () => refresh({ output: output.node }).catch(lost);
  return button;
}

function show(now) {
  const list = JSON.stringify([now.outputs, now.chosen]);
  if (list !== shown) {
    shown = list;
    $("outputs").replaceChildren(...[{ node: "", name: "Automatic (TV)" }, ...now.outputs].map((output) => row(output, now.chosen)));
  }
  $("say").textContent = now.line || (now.on ? `The sound comes out of: ${now.on}` : "There is no output at the moment.");
  if (Date.now() < moving) return;
  $("level").value = now.level;
  $("much").textContent = now.level ? `${now.level}%` : "Off";
}

async function refresh(data = {}) {
  show(await ask("sound", data));
  if (!$("enter").hidden) open("where");
}

$("level").oninput = () => {
  moving = Date.now() + 600;
  $("much").textContent = Number($("level").value) ? `${$("level").value}%` : "Off";
  clearTimeout($("level").timer);
  $("level").timer = setTimeout(() => refresh({ level: Number($("level").value) }).catch(lost), 120);
};
$("test").onclick = () => refresh({ test: true }).catch(lost);

function lost(reason) {
  if (reason instanceof Outside) { enter(); return; }
  $("say").textContent = reason instanceof No ? reason.message : "No connection to the Raspberry Pi. This page keeps trying.";
}

keep(async () => { if (line && $("enter").hidden) await refresh().catch(lost); }, () => 2000);
if (line) refresh().then(() => open("where")).catch((reason) => { if (reason instanceof Outside) enter(); else { open("where"); lost(reason); } });
else enter();
