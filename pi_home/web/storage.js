"use strict";

let card = null, app = "", trail = [], fresh = false, doomed = null;       // app: that somebody looks at. trail: the folders that somebody has gone into. fresh: old news may go. doomed: what a question is about
const marked = new Set();
const put = (id, text) => { $(id).textContent = text; $(id).hidden = !text; };
const size = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : bytes >= 1e6 ? `${Math.round(bytes / 1e6)} MB` : `${Math.round(bytes / 1e3)} KB`);
const many = (count, word = "file") => `${count.toLocaleString("en-US")} ${word}${count === 1 ? "" : "s"}`;
const part = (kind) => ({ app: 0, home: 0, folder: 1, rest: 1, system: 2 }[kind]);
const here = () => trail[trail.length - 1];

/** A row with a name and a size. */
function row(tag, name, value, act) {
  const box = document.createElement(tag), words = document.createElement("b"), much = document.createElement("span");
  box.className = "row";
  words.textContent = name;
  much.textContent = value;
  box.append(words, much);
  if (tag === "button") { box.type = "button"; box.onclick = act; }
  return box;
}

function pair(name, value) {
  const term = document.createElement("dt"), what = document.createElement("dd");
  term.textContent = name;
  what.textContent = value;
  return [term, what];
}

function showCard(now) {
  put("total", now.total ? `${size(now.free)} of ${size(now.total)} free` : "One moment");
  const bars = [...$("bar").children], parts = [...$("parts").querySelectorAll("dd")];
  now.parts.forEach((bytes, number) => {
    bars[number].style.flexGrow = bytes;
    bars[number].hidden = bytes < 1e6;
    parts[number].textContent = now.known || number === 4 ? size(bytes) : "\u2026";
  });
  put("other", now.other.length ? `Your files are on another disk: ${size(now.other[1])} of ${size(now.other[0])} are free there.` : "");
  const all = now.waste.reduce((sum, waste) => sum + waste.size, 0);
  $("clean").hidden = Boolean(now.busy) || all < 1e6;
  $("clean").textContent = `Clean up: ${size(now.spare || all)} can go`;
  $("tidy").hidden = !now.known || Boolean(now.busy) || all >= 1e6;
  const system = now.known ? [{ kind: "system", id: "", name: "The system", size: now.parts[2] }] : [];
  $("things").replaceChildren(...[...now.things, ...system].sort((a, b) => b.size - a.size).map((thing) => {
    const words = thing.files ? `${size(thing.size)}, ${many(thing.files)}` : thing.kind === "folder" ? "Empty" : size(thing.size), acts = { app: () => into(thing.id), folder: () => walk([{ path: thing.id, name: thing.name }]), rest: () => walk([{ path: "", name: thing.name }]) };
    const box = row(acts[thing.kind] ? "button" : "div", thing.name, words, acts[thing.kind]), dot = document.createElement("i");
    dot.className = `dot part${part(thing.kind)}`;
    box.prepend(dot);
    return box;
  }));
  $("wastes").replaceChildren(...now.waste.flatMap((waste) => pair(waste.words, size(waste.size) + (waste.can ? "" : ", not yet"))));
  const [words, command] = now.missing.split(": "), code = document.createElement("code");
  put("missing", command ? `${words}:` : words);
  if (command) { code.textContent = command; $("missing").append(code); }
  $("clean-go").disabled = !now.spare;
  $("clean-go").textContent = now.spare ? `Clean up now, frees ${size(now.spare)}` : "Nothing can go yet";
}

function showApp(now) {
  const thing = now.things.find((one) => one.kind === "app" && one.id === app);
  if (!thing) { app = ""; if (!$("app").hidden) open("card"); return; }
  put("app-name", thing.name);
  for (const what of ["code", "data", "cache"]) $(`app-${what}`).textContent = thing[what] ? size(thing[what]) : "Nothing";
  $("app-costly").replaceChildren(...thing.costly.map((one) => (one.size && !now.busy ? row("button", one.title, `${size(one.size)} \u203a`, () => part_with(one)) : row("div", one.title, one.size ? size(one.size) : "Nothing"))));
  $("clear").hidden = Boolean(now.busy) || !thing.cache;
  $("clear").textContent = `Clear the cache, frees ${size(thing.cache)}`;
  $("uninstall").hidden = !now.shop || Boolean(now.busy);
}

function showFolder(now, changed) {
  const folder = now.folder, items = folder?.items || [], files = items.filter((item) => !item.folder);
  if (!folder || folder.path !== here().path) return;
  if (changed) {
    for (const mark of [...marked]) if (!files.some((item) => item.mark === mark)) marked.delete(mark);
    put("folder-name", trail.map((one) => one.name).join(" \u203a "));
    put("folder-facts", folder.looking ? "One moment \u2026" : folder.gone ? "This folder is not there any more." : items.length ? `${size(folder.size)}, the largest first` : "Nothing is in here.");
    put("more", folder.more > 0 ? `and ${many(folder.more, "smaller one")}` : "");
    $("items").replaceChildren(...items.map((item) => {
      if (item.folder) return row("button", item.label, `${size(item.size)}, ${many(item.files)} \u203a`, () => walk([...trail, { path: [here().path, item.name].filter(Boolean).join("/"), name: item.name, item }]));
      const box = row("label", item.label, size(item.size)), tick = document.createElement("input");
      tick.type = "checkbox";
      tick.checked = marked.has(item.mark);
      tick.onchange = () => { if (tick.checked) marked.add(item.mark); else marked.delete(item.mark); showMarks(); };
      box.prepend(tick);
      return box;
    }));
  }
  showMarks();
}

function showMarks() {
  const files = (card.folder?.items || []).filter((item) => !item.folder), chosen = files.filter((item) => marked.has(item.mark));
  $("delete").hidden = !chosen.length || Boolean(card.busy);
  $("delete").textContent = `Delete ${many(chosen.length)}, frees ${size(chosen.reduce((sum, item) => sum + item.size, 0))}`;
  $("mark-all").hidden = files.length < 3 || Boolean(card.busy);
  $("mark-all").textContent = chosen.length === files.length ? "Mark nothing" : "Mark all files";
  $("whole").hidden = !here().item || Boolean(chosen.length) || Boolean(card.busy) || Boolean(card.folder?.gone);
}

function show(now) {
  const lists = (from) => JSON.stringify(from && { ...from, folder: null, note: "" }), before = card;
  card = now;
  if (!before || lists(before) !== lists(now)) showCard(now);
  if (app) showApp(now);
  if (trail.length) showFolder(now, !before || JSON.stringify(before.folder) !== JSON.stringify(now.folder));
  for (const work of document.querySelectorAll(".work")) {
    work.hidden = !now.busy && now.known;
    work.querySelector("p").textContent = now.busy || "Counting everything for the first time";
  }
  for (const say of document.querySelectorAll(".say")) {
    say.textContent = now.note;
    say.hidden = !now.note || Boolean(now.busy);
    say.classList.toggle("bad", !now.good);
  }
  $("store").hidden = !now.shop;
}

async function refresh(what = "storage", data = {}) {
  const place = trail.length ? { path: here().path } : {}, renew = what === "storage" && fresh;
  fresh = false;
  show(await ask(what, { ...place, ...(renew ? { new: true } : {}), ...data }));
  if (!$("enter").hidden) open("card");
}

const act = (what, data) => refresh(what, data).catch(lost).then(() => again());
function leave() { fresh = true; app = ""; trail = []; marked.clear(); open("card"); act(); }
function into(id) { fresh = true; app = id; showApp(card); open("app"); act(); }
function walk(way) {
  fresh = true;
  trail = way;
  marked.clear();
  card.folder = null;
  put("folder-name", way.map((one) => one.name).join(" \u203a "));
  put("folder-facts", "One moment \u2026");
  put("more", "");
  $("items").replaceChildren();
  showMarks();
  open("folder");
  act();
}

/** The question before something goes that an app needs hours to make again. */
function part_with(one) {
  doomed = { hoard: one.path };
  put("sure-title", `Delete \u201c${one.title}\u201d?`);
  $("sure-names").replaceChildren();
  put("sure-text", `${one.loss} This frees ${size(one.size)}. Your files, saves and settings stay.`);
  open("sure");
}

function sure(title, items, path, after) {
  doomed = { path, marks: items.map((item) => item.mark).join(""), after };
  put("sure-title", title);
  const names = items.slice(0, 5).map((item) => (item.folder ? `${item.label} with ${many(item.files)}` : item.label));
  if (items.length > 5) names.push(`and ${items.length - 5} others`);
  $("sure-names").replaceChildren(...names.map((name) => { const entry = document.createElement("li"); entry.textContent = name; return entry; }));
  put("sure-text", `This frees ${size(items.reduce((sum, item) => sum + item.size, 0))}. It cannot be undone.`);
  open("sure");
}

for (const button of document.querySelectorAll("[data-to]")) button.onclick = leave;
$("clean").onclick = () => open("waste");
$("clean-go").onclick = () => { open("card"); act("clean"); };
$("clear").onclick = () => act("clear", { id: app });
$("uninstall").onclick = () => { location.href = `/store#uninstall/${app}`; };
$("up").onclick = () => (trail.length > 1 ? walk(trail.slice(0, -1)) : leave());
$("mark-all").onclick = () => {
  const files = card.folder.items.filter((item) => !item.folder), all = files.every((item) => marked.has(item.mark));
  for (const item of files) if (all) marked.delete(item.mark); else marked.add(item.mark);
  for (const [number, tick] of [...$("items").querySelectorAll("input")].entries()) tick.checked = marked.has(files[number].mark);
  showMarks();
};
$("delete").onclick = () => {
  const chosen = card.folder.items.filter((item) => marked.has(item.mark));
  sure(`Delete ${chosen.length === 1 ? "this file" : many(chosen.length)}?`, chosen, here().path, trail);
};
$("whole").onclick = () => sure("Delete this folder?", [here().item], trail[trail.length - 2].path, trail.slice(0, -1));
$("sure-no").onclick = () => open(doomed.hoard ? "app" : "folder");
$("sure-go").onclick = () => {
  if (doomed.hoard) { open("app"); act("drop", { id: app, path: doomed.hoard }); return; }
  const { path, marks, after } = doomed;
  trail = after;
  marked.clear();
  open("folder");
  act("erase", { path, marks });
};

function lost(reason) {
  if (reason instanceof Outside) { enter(); return; }
  for (const say of document.querySelectorAll(".say")) {
    say.textContent = reason instanceof No ? reason.message : "No connection to the Raspberry Pi. This page keeps trying.";
    say.hidden = false;
    say.classList.add("bad");
  }
}

const again = keep(async () => { if (line && $("enter").hidden) await refresh().catch(lost); }, () => (!card?.known || card.busy || card.folder?.looking || trail.length && !card.folder ? 1000 : 5000));
fresh = true;
if (line) refresh().then(() => open("card")).catch((reason) => { if (reason instanceof Outside) enter(); else { open("card"); lost(reason); } });
else enter();
