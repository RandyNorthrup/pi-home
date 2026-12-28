"use strict";

/* The page for files: what is in the folders, and a queue that brings new files over
   piece by piece. Each piece says where it belongs, and the Raspberry Pi says how much
   it has. So after a lost connection everything goes on where it stopped. */

let now = null, here = "", listing = null;      // here: the folder that is open, such as "Music/Some Album"
let jobs = [], working = false, halted = false, request = null, turn = 0;
const JUNK = /^(\.|Thumbs\.db$|desktop\.ini$)/i, PICTURE = /^\.(jpe?g|png|gif|webp|bmp)$/;
const SMALL = 256 * 1024;                       // bytes of a piece on a very weak line
let step = 4 * SMALL;                           // of the next one. It grows while the line is good
const QUIET = 25000, CLOSING = 180000;          // milliseconds without any progress. At the end of a file the card has to write what is still in the memory

const wait = (milliseconds) => new Promise((done) => setTimeout(done, milliseconds));
const put = (id, text) => { $(id).textContent = text; $(id).hidden = !text; };
const size = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)}\u00a0GB` : bytes >= 1e6 ? `${Math.round(bytes / 1e6)}\u00a0MB` : `${Math.ceil(bytes / 1e3)}\u00a0KB`);
const kinds = (folder) => folder.types.map((type) => type.slice(1).toUpperCase()).join(", ");
const many = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

function make(tag, text, name) {
  const part = document.createElement(tag);
  if (tag === "button") part.type = "button";
  if (text) part.textContent = text;            // never as HTML: the names of files come from anywhere
  if (name) part.className = name;
  return part;
}

/* ---------- the folders ---------- */
const known = (path) => now.folders.filter((folder) => path === folder.path || path.startsWith(`${folder.path}/`)).sort((a, b) => b.path.length - a.path.length)[0];

function showFolders() {
  put("space", `${size(now.room)} free`);
  put("playing", now.app && `${now.app} is on right now. Files go on arriving meanwhile.`);
  $("folder-list").replaceChildren(...now.folders.map((folder) => {
    const row = make("button", "", "row folder"), words = make("div");
    words.append(make("b", folder.title), make("small", folder.about || kinds(folder)));
    row.append(words, make("span", folder.count ? String(folder.count) : ""));
    row.onclick = () => walk(folder.path).catch(lost);
    return row;
  }));
}

/* The button of a phone for "back" leads through the folders, and not away from this page.
   So each step deeper is a step for the browser as well, and every way back is one of its steps. */
let place = "", held = "";      // place: "" for all folders, "share", or the folder that is open. held: the file in it that is open
let answer = () => {};          // to the question that is open, by the number of the choice

async function visit(to, file = "") {
  read();
  if (to && to !== "share") await enterFolder(to, file);
  else { here = ""; open(to || "folders"); refresh().catch(lost); }
  place = to;
  held = $("one").hidden ? "" : file;
}

async function walk(to, file = "") {
  await visit(to, file);
  history.pushState({ place, file: held }, "");
}

addEventListener("popstate", (event) => {
  const stay = () => history.pushState({ place, file: held }, "");
  if ($("sure").hidden) { visit(event.state?.place ?? "", event.state?.file).catch((reason) => { stay(); lost(reason); }); return; }
  stay();                                       // nobody answers a question with it: that is the choice which changes nothing
  answer(-1);
});

async function enterFolder(path, file) {
  put("folder-error", "");
  put("one-error", "");
  const fresh = await ask("look", { folder: path });      // without an answer everything stays where it is
  here = path;
  listing = fresh;
  showFolder();
  open(showFile(file) ? "one" : "folder");
}

/** The page of a file: what somebody can do with it. False if it is not there any more. */
function showFile(name) {
  const file = [...listing.files, ...listing.waiting].find((one) => (one.id || one.name) === name);
  if (!file) return false;
  put("one-title", file.name);
  put("one-about", file.id ? arriving(file) : size(file.size));
  $("one-get").hidden = $("one-rename").hidden = Boolean(file.id);
  return true;
}

const arriving = (file) => (file.now ? `Arriving, ${percent(file)}` : `${percent(file)} of ${size(file.size)} is here. Choose it again, and it goes on.`);

function showFolder() {
  const folder = known(here), inside = here.slice(folder.path.length + 1).split("/").filter(Boolean);
  const steps = ["All folders", folder.title, ...inside].slice(0, -1).map((name, number) => {
    const step = make("button", name);
    step.onclick = () => history.go(number - inside.length - 1);
    return step;
  });
  $("path").replaceChildren(...steps);
  put("folder-title", inside.at(-1) || folder.title);
  put("folder-about", folder.about);
  put("folder-kinds", folder.types.length && kinds(folder));
  // An iPhone turns its photos into JPEG if a page wants pictures of these kinds.
  $("files").accept = folder.types.length && folder.types.every((type) => PICTURE.test(type)) ? "image/jpeg,image/png,image/gif,image/webp,image/bmp" : "";
  $("list").replaceChildren(
    ...listing.waiting.map((file) => row(file.name, arriving(file), "half", here, file.id)),
    ...listing.folders.map((name) => row(name, "Folder", "folder inside", `${here}/${name}`)),
    ...listing.files.map((file) => row(file.name, size(file.size), "", here, file.name)));
  const empty = !listing.waiting.length && !listing.folders.length && !listing.files.length;
  $("folder-rename").hidden = $("folder-delete").hidden = !inside.length || now.folders.some((one) => one.path === here || one.path.startsWith(`${here}/`));
  put("list-note", empty ? "Nothing is here yet." : listing.more ? `And ${listing.more} more.` : "");
}

const percent = (file) => `${Math.floor(100 * file.have / Math.max(1, file.size))}%`;

function row(name, about, kind, folder, file) {
  const line = make("button", "", `row file ${kind}`), words = make("div");
  words.append(make("b", name), make("small", about));
  line.append(words);
  line.onclick = () => walk(folder, file).catch(lost);
  return line;
}

/** Does something with what is open, and says on this page if that did not work. */
const act = (work) => () => work().catch((reason) => { if (reason instanceof No) put($("one").hidden ? "folder-error" : "one-error", reason.message); else lost(reason); });
const parent = () => here.split("/").slice(0, -1).join("/"), last = () => here.split("/").pop();

$("folder-new").onclick = act(async () => {
  if (await question("Name of the new folder", "", [], ["Make it", "Cancel"], { field: "" }) !== 0) return;
  const { name } = await ask("make", { folder: here, name: $("sure-field").value });
  await walk(`${here}/${name}`);
});

/** The step to a file or a folder that is not there any more, or not under this name, becomes the one before it. */
async function leave(work) {
  const above = held ? here : parent(), value = await work(above);
  held = "";
  history.back();
  return value;
}

const SAVES = "Some games only start with the name that they came with, and what you have saved belongs to that name.";
async function rename(name, text) {
  const end = held && (name.match(/\.[a-z0-9]{1,10}$/i) || [""])[0], words = [end && `The ending ${end} stays.`, here.startsWith("Games") && SAVES].filter(Boolean).join(" ");
  if (await question("New name", words, [], ["Rename", "Cancel"], { field: name.slice(0, name.length - end.length) }) !== 0) return;
  await leave((folder) => ask("rename", { folder, name, new: $("sure-field").value }));
}
$("one-rename").onclick = act(() => rename(held));
$("folder-rename").onclick = act(() => rename(last()));

async function remove(name, id, text) {
  if (await question(`Delete ${name}?`, text, [], ["Delete", "Keep"], { bad: true }) !== 0) return;
  await leave((folder) => ask("delete", { folder, name: id }));
}
$("one-delete").onclick = act(() => remove($("one-title").textContent, held, "This cannot be undone."));
$("folder-delete").onclick = act(() => remove(last(), last(), "The folder goes with everything in it. This cannot be undone."));

/** Resolves with the number of the choice. ``field``: what is in a line that somebody can type into. */
function question(title, text, names, choices, { bad = false, field = null } = {}) {
  read();
  const before = [...document.querySelectorAll("main > section")].find((part) => !part.hidden).id;
  put("sure-title", title);
  put("sure-text", text);
  $("sure-list").replaceChildren(...names.map((name) => make("li", name)));
  $("sure-list").hidden = !names.length;
  $("sure-form").hidden = field === null;
  $("sure-field").value = field || "";
  open("sure");
  if (field !== null) $("sure-field").focus();
  return new Promise((done) => {
    answer = (number) => { open(before); done((number + choices.length) % choices.length); };
    $("sure-choices").replaceChildren(...choices.map((label, number) => {
      const button = make("button", label, number ? "plain" : bad ? "go bad" : "go");
      button.onclick = () => answer(number);
      return button;
    }));
  });
}

$("sure-form").onsubmit = (event) => { event.preventDefault(); answer(0); };

/* ---------- a file for this device ---------- */
let gets = [];                  // what is on its way. The browser gets it by itself, so it also goes on without this page

$("one-get").onclick = act(async () => {
  const gift = await ask("get", { folder: here, name: held }), link = make("a");
  link.href = gift.address;
  link.download = gift.name;
  link.click();
  gets.push({ ...gift, have: 0, state: "waits" });
  showGets();
  soon();
});

function showGets() {
  $("getting").replaceChildren(...gets.map((gift) => {
    const box = make("div"), line = make("p"), bar = make("progress"), stop = make("button", "Stop", "plain");
    line.append(make("b", gift.name));
    bar.max = gift.size || 1;
    bar.value = gift.have;
    stop.onclick = () => ask("stop", { ids: [gift.id] }).then(() => { gift.halted = true; soon(); }).catch(lost);
    box.append(line, bar, make("p", gift.state === "waits" ? "This device asks where to put it, or begins in a moment." : `${Math.floor(100 * gift.have / Math.max(1, gift.size))}% of ${size(gift.size)}`), stop);
    return box;
  }));
}

async function follow() {
  if (!gets.length || !line) return;
  const states = await ask("got", { ids: gets.map((gift) => gift.id) });
  const over = [];
  for (const gift of gets) {
    Object.assign(gift, states[gift.id] || { state: "stopped" });
    if (gift.state === "done" || gift.state === "stopped") over.push(gift);
  }
  gets = gets.filter((gift) => !over.includes(gift));
  showGets();
  for (const gift of over) {
    if (gift.state === "done") { tell(`${gift.name} is on this device now. Look among its downloads.`); fine = true; }
    else { tell(gift.halted ? "Stopped." : `${gift.name} did not arrive on this device. Get it once more.`); fine = Boolean(gift.halted); }
  }
}
const soon = keep(() => follow().catch(() => {}), () => 1000);

/* ---------- what somebody has chosen or dropped ---------- */
async function add(items) {
  const folder = here, found = [];
  let room = 0;
  put("folder-error", "");
  if (!items.length) return;
  for (let first = 0; first < items.length; first += 50) {
    const answer = await ask("check", { folder, names: items.slice(first, first + 50).map((item) => item.name) });
    found.push(...answer.files);
    room = answer.room;
  }
  const names = new Set();
  let good = [];
  const wrong = [];
  items.forEach((item, number) => {
    const { name, fits, there } = found[number];
    if (!fits) { wrong.push(name); return; }
    good.push({ file: item.file, folder, name, there, how: names.has(name) ? "both" : "", have: 0 });   // phones like to give all pictures the same name
    names.add(name);
  });
  if (wrong.length) put("folder-error", `Left out, because ${wrong.length === 1 ? "it does" : "they do"} not belong here: ${few(wrong)}`);
  const old = good.filter((job) => job.there && !job.how);
  if (old.length) {
    const title = old.length === 1 ? `${old[0].name} is there already` : `${old.length} of these files are there already`;
    const choice = await question(title, "", old.length === 1 ? [] : old.map((job) => job.name), [old.length === 1 ? "Replace it" : "Replace them", "Keep both", old.length === 1 ? "Leave it out" : "Leave them out"]);
    if (choice === 2) good = good.filter((job) => !old.includes(job)); else for (const job of old) job.how = choice === 0 ? "replace" : "both";
  }
  const half = (job) => (listing.waiting.find((file) => file.name === job.name && file.size === job.file.size) || { have: 0 }).have;
  const needed = good.reduce((sum, job) => sum + job.file.size - half(job), 0), queued = jobs.filter((job) => !job.state).reduce((sum, job) => sum + job.file.size - job.have, 0);
  if (needed + queued > room) {
    put("folder-error", `There is not enough space. This needs ${size(needed)}, and ${size(Math.max(0, room - queued))} are free. 1\u00a0GB always stays free for the Raspberry Pi.`);
    return;
  }
  if (!good.length) return;
  if (!working) { jobs = []; $("result").hidden = true; }
  jobs.push(...good);
  work();
}

const few = (names) => (names.length > 4 ? `${names.slice(0, 3).join(", ")} and ${names.length - 3} more` : names.join(", "));

$("files").onchange = () => {
  const items = [...$("files").files].map((file) => ({ file, name: file.name }));
  add(items).catch(lost).finally(() => { $("files").value = ""; });
};

/** Files and folders that a computer has dropped here. The names begin with the folders that they were in. */
async function gather(transfer) {
  const found = [], entries = [...transfer.items].map((item) => (item.webkitGetAsEntry ? item.webkitGetAsEntry() : null)).filter(Boolean), files = [...transfer.files];
  const walk = async (entry, before) => {
    if (JUNK.test(entry.name)) return;
    if (entry.isFile) {
      const file = await new Promise((done, no) => entry.file(done, no));
      found.push({ file, name: before + file.name });
      return;
    }
    const reader = entry.createReader();
    for (;;) {
      const some = await new Promise((done, no) => reader.readEntries(done, no));
      if (!some.length) return;
      for (const one of some) await walk(one, `${before}${entry.name}/`);
    }
  };
  for (const entry of entries) await walk(entry, "");
  return entries.length ? found : files.map((file) => ({ file, name: file.name }));
}

const over = (yes) => document.body.classList.toggle("over", yes && !$("folder").hidden);
addEventListener("dragover", (event) => { event.preventDefault(); over(true); });
addEventListener("dragleave", (event) => { if (!event.relatedTarget) over(false); });
addEventListener("drop", (event) => {
  event.preventDefault();
  over(false);
  if (!$("folder").hidden) gather(event.dataTransfer).then(add).catch(lost);
  else if (!$("folders").hidden) tell("Open a folder first, and drop the files there.");
});

/* ---------- the queue ---------- */
class Again extends Error {}      // the Raspberry Pi has not taken this piece. Asking once more tells why

async function work() {
  if (working) return;
  working = true;
  halted = false;
  pace.length = 0;
  for (let job; !halted && (job = jobs.find((one) => !one.state)); ) {
    try {
      job.state = await deliver(job);
    } catch (reason) {
      job.state = "failed";
      job.why = reason instanceof No ? reason.message : "That did not work.";
    }
  }
  working = false;
  $("sending").hidden = true;
  document.title = "Files";
  finish();
}

/** Brings one file over, however often the connection is lost. */
async function deliver(job) {
  for (let tries = 0; !halted;) {
    try {
      const start = await ask("begin", { folder: job.folder, name: job.name, size: job.file.size, modified: Math.round(job.file.lastModified), how: job.how });
      if (start.there) throw new No("There is a file with this name already.");
      if (start.done) return "done";
      job.have = start.have;
      job.id = start.id;
      draw(job, "");
      while (!halted) {
        const began = Date.now(), answer = await piece(job, start.id), took = Date.now() - began;
        step = took < 5000 ? Math.min(2 * step, now.piece) : took > 15000 ? Math.max(step / 2, SMALL) : step;
        tries = 0;
        job.have = answer.have;
        if (answer.done) return "done";
      }
    } catch (reason) {
      if (halted) break;
      if (reason instanceof No) throw reason;
      if (!(await readable(job.file))) throw new No("This device does not let the page read it any more.");
      if (reason instanceof Outside) {
        draw(job, "It goes on once you have typed the code.");
        await outside();
        while (!line && !halted) await wait(300);
        continue;
      }
      tries += 1;
      step = Math.max(step / 4, SMALL);         // so that less is lost the next time
      if (reason instanceof Again && tries > 6) throw new No(reason.message);
      if (tries > 1) draw(job, "No connection to the Raspberry Pi. It goes on by itself.");
      await wait(Math.min(500 * 2 ** tries, 8000));
    }
  }
  if (job.id) await ask("rest", { id: job.id }).catch(() => {});
  return "stopped";
}

const readable = (file) => file.slice(0, 1).arrayBuffer().then(() => true, () => false);

const TABLE = Uint32Array.from({ length: 256 }, (_, number) => { for (let bit = 0; bit < 8; bit++) number = number & 1 ? 0xedb88320 ^ (number >>> 1) : number >>> 1; return number; });
function checksum(bytes) {      // CRC-32
  let sum = -1;
  for (let at = 0; at < bytes.length; at++) sum = TABLE[(sum ^ bytes[at]) & 255] ^ (sum >>> 8);
  return ~sum >>> 0;
}

async function piece(job, id) {
  const from = job.have, part = new Uint8Array(await job.file.slice(from, from + step).arrayBuffer()), sum = checksum(part);
  return new Promise((done, no) => {
    const sending = request = new XMLHttpRequest();
    let limit = QUIET, seen = Date.now();
    const watch = setInterval(() => { if (Date.now() - seen > limit) sending.abort(); }, 1000);
    const end = (then) => () => { clearInterval(watch); request = null; then(); };
    sending.open("POST", "/api/piece");
    sending.setRequestHeader("X-Pi-Home", "1");
    sending.setRequestHeader("X-Pi-Home-Piece", `${line.session} ${seal(line.shared, { id, at: from, turn: ++turn, sum })}`);
    sending.upload.onprogress = (event) => { seen = Date.now(); draw(job, "", from + event.loaded); };
    sending.upload.onload = () => { seen = Date.now(); limit = CLOSING; };
    sending.onload = end(() => {
      let answer = {};
      try { answer = JSON.parse(sending.responseText); } catch { /* not from the Raspberry Pi */ }
      if (sending.status === 200) done(answer); else no(new Again(answer.error || "That did not work."));
    });
    sending.onerror = sending.onabort = end(() => no(new Away()));
    sending.send(part);
  });
}

const pace = [];        // [when, how much of all files was here], of the last seconds
let drawn = 0;
function draw(job, note, have = job.have) {
  const moment = Date.now(), all = jobs.reduce((sum, one) => sum + one.file.size, 0), before = jobs.slice(0, jobs.indexOf(job)).reduce((sum, one) => sum + one.file.size, 0) + have;
  if (!pace.length || moment - pace.at(-1)[0] > 250) pace.push([moment, before]);
  while (pace.length > 2 && moment - pace[0][0] > 12000) pace.shift();
  if (!note && moment - drawn < 150 && !$("sending").hidden) return;
  drawn = moment;
  $("sending").hidden = false;
  put("sending-what", job.name);
  put("sending-how", jobs.length > 1 ? `${jobs.indexOf(job) + 1} of ${jobs.length}` : "");
  $("sending-bar").value = all ? before / all : 1;
  const share = `${Math.floor(all ? 100 * before / all : 100)}%`, [first, then] = pace[0], speed = moment - first > 1500 ? 1000 * (before - then) / (moment - first) : 0;
  put("sending-note", note || [share, speed > 0 && `${(speed / 1e6).toFixed(1)} MB/s`, speed > 0 && left((all - before) / speed)].filter(Boolean).join(" \u00b7 "));
  document.title = `${share} \u00b7 Files`;
}

const left = (seconds) => (seconds < 60 ? "less than a minute" : seconds < 5400 ? `about ${many(Math.round(seconds / 60), "minute")}` : `about ${many(Math.round(seconds / 3600), "hour")}`);

function finish() {
  const done = jobs.filter((job) => job.state === "done"), failed = jobs.filter((job) => job.state === "failed"), stopped = jobs.find((job) => job.state === "stopped");
  const words = [done.length ? (done.length === 1 ? `${done[0].name} is on the Raspberry Pi.` : `${done.length} files are on the Raspberry Pi.`) : ""];
  if (stopped) words.push(stopped.have ? `${stopped.name} is not complete. What is here of it waits for three days: choose it again, and it goes on.` : "Stopped.");
  if (failed.length) words.push(failed.length === 1 ? "This file did not make it:" : "These files did not make it:");
  tell(words.filter(Boolean).join(" "), failed.map((job) => `${job.name}: ${job.why}`));
  fine = !failed.length && !stopped;
  refresh().catch(lost);
}

let fine = false;               // whether there is nothing but good news. That goes by itself as soon as somebody does the next thing
function read() { if (fine) $("result").hidden = true; }

function tell(text, names = []) {
  fine = false;
  $("result-text").textContent = text;
  $("result-list").replaceChildren(...names.map((name) => make("li", name)));
  $("result-list").hidden = !names.length;
  $("result").hidden = false;
}

$("result-ok").onclick = () => { $("result").hidden = true; };
$("sending-stop").onclick = () => { halted = true; if (request) request.abort(); };
addEventListener("beforeunload", (event) => { if (working) event.preventDefault(); });

/* ---------- the network share ---------- */
function showShare() {
  const share = now.share;
  $("share-open").hidden = $("share-open").previousElementSibling.hidden = !share;
  if (!share) return;
  put("share-short", share.busy ? "One moment" : share.on ? "On" : "Off");
  $("share-on").checked = share.on || share.busy.startsWith("Getting") || share.busy.endsWith("on");
  $("share-on").disabled = $("share-renew").disabled = Boolean(share.busy) || !share.there;
  put("share-state", share.busy ? `${share.busy} \u2026` : share.on ? "On" : "Off");
  put("share-note", share.note || (share.there ? "" : "This needs the installer once more. On the Raspberry Pi: sudo pi-home/scripts/install.sh"));
  $("share-how").hidden = !share.on;
  if (!share.on) return;
  for (const what of ["windows", "others", "user", "password"]) $(`share-${what}`).textContent = share[what];
  $("share-addresses").textContent = share.near.map(([windows, others]) => `${windows}   or   ${others}`).join("\n");
  $("share-near").hidden = !share.near.length;
}

const change = (data) => ask("share", data).then((answer) => { now = answer; showShare(); }).catch(lost);
$("share-open").onclick = () => walk("share").catch(lost);
$("share-back").onclick = () => history.back();
$("share-on").onchange = () => change({ on: $("share-on").checked });
$("share-renew").onclick = async () => {
  if (await question("Make a new password?", "Every computer that uses the folder now has to type the new one.", [], ["Make a new one", "Keep this one"]) === 0) change({ on: true, renew: true });
};

/* ---------- all together ---------- */
$("folder-back").onclick = $("one-back").onclick = () => history.back();

async function refresh() {
  now = await ask("files");
  for (const place of ["folder-error", "one-error"]) if ($(place).textContent === GONE) put(place, "");
  if ($("result-text").textContent === GONE) $("result").hidden = true;
  showFolders();
  showShare();
  if (here && !($("folder").hidden && $("one").hidden)) {
    const folder = here, fresh = await ask("look", { folder });
    if (folder === here && JSON.stringify(fresh) !== JSON.stringify(listing)) {
      listing = fresh;
      showFolder();
      if (!$("one").hidden && !showFile(held)) history.back();       // somebody else has deleted it, or all of it has arrived
    }
  }
  if (!$("enter").hidden) open(here ? "folder" : "folders");
}

async function outside() {
  await enter();
  await cover();
}

/** While an app is on, the display is not free for the code. */
async function cover() {
  const hello = await stillHere().catch(() => null);
  if (!hello) return;
  put("covered", hello.app && `${hello.app} is on, so the display cannot show a code right now. Hold the home button of the controller to go back to the home screen, and this page goes on.`);
  asked(hello.shown);
  if (hello.app) $("show-code").hidden = true;
  document.querySelector("#code-form .hint").hidden = Boolean(hello.app) && !hello.shown;
}

const GONE = "No connection to the Raspberry Pi. This page keeps trying.";

function lost(reason) {
  if (reason instanceof Outside) { outside(); return; }
  const text = reason instanceof No ? reason.message : GONE;
  const place = ["folder", "one"].find((name) => !$(name).hidden);
  if (place) put(`${place}-error`, text); else tell(text);
}

let seen = 0;
keep(async () => {
  if (!$("enter").hidden) { if (!$("covered").hidden) await cover(); return; }
  if (!line || !now || !$("sure").hidden || !(now.share && now.share.busy) && Date.now() - seen < 4000) return;
  seen = Date.now();
  await refresh().catch(lost);
}, () => 2500);

(async () => {
  const pass = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);        // the code from the picture is nobody's business later
  if (pass) await comeIn(pass).catch(() => {});
  try {
    if (!line) throw new Outside();
    await refresh();
    open("folders");
  } catch (reason) {
    if (reason instanceof Outside) {
      await outside();
      if (pass) document.querySelector("#code-form .error").textContent = "The code in the picture is not good any more. Scan it once more, or type the one below.";
    } else tell("The Raspberry Pi does not answer. Is this device in the same network?");
  }
})();
