"use strict";

/* What somebody holds at this phone, tablet or computer: the controls on the glass, fingers on
   the picture, a keyboard, a mouse, or a controller. All of it goes to the Raspberry Pi, where
   it looks like a real one of each.

   Which buttons there are, and what stands on them, comes from there with the news. Buttons
   have the names of an Xbox controller, by their place (see controls.py). */

const pad = $("pad"), video = $("screen");
const wait = (milliseconds) => new Promise((done) => setTimeout(done, milliseconds));
const AGAIN = 150, PACE = 40, BRIEF = 50, AWAKE = 20000, CALM = 5000;     // milliseconds: tell again what is held, tell how something moves, the least that a button is down, keep the controller, and until the buttons go in a film
const EVERYTHING = { name: "", way: "both", look: true, rows: [], typing: false, menu: false, film: false, buttons: { a: "A", b: "B", x: "X", y: "Y", lb: "LB", rb: "RB", lt: "LT", rt: "RT", select: "Select", start: "Start" } };
const down = new Map();         // what is down, and what holds it: a finger, a key, or a controller at this phone
const lean = {};                // where the sticks are, from -1 to 1. One that rests is not in here
const glass = {};               // where fingers are on the picture, from 0 to 1
const typed = new Map();        // the keys that are down, for a program that wants a keyboard
const mouse = { at: null, down: new Set(), wheel: 0 };
const pending = [];             // what the Raspberry Pi has to hear, in order. A short tap is not lost, however slow the network is
let last = null, said = 0, telling = false, wake = () => {};
const uses = { pads: false, glass: false, keys: false, mouse: false };        // only what this page has used is told. Everything else would make a device that nobody needs

/* ---------- telling ---------- */
const held = () => [...new Set([...down.values()].flat())].sort();
const rest = (milliseconds) => new Promise((go) => { wake = go; setTimeout(go, milliseconds); });
const same = (one, other) => Boolean(one && other) && one.parts.join() === other.parts.join();

/** What is pressed now. ``parts`` is everything that comes and goes, and not where it is. */
function state() {
  const buttons = held(), fingers = Object.keys(glass), keys = [...new Set(typed.values())];
  return {
    parts: [...buttons, ...Object.keys(lean).map((name) => `stick ${name}`), ...fingers.map((name) => `finger ${name}`), ...keys.map((name) => `key ${name}`), ...[...mouse.down].map((name) => `mouse ${name}`)],
    words: { ...(uses.pads && { down: buttons, sticks: { ...lean } }), ...(uses.glass && { fingers: { ...glass } }), ...(uses.keys && { keys }), ...(uses.mouse && mouse.at && { mouse: { at: mouse.at, down: [...mouse.down] } }) },
  };
}

/** Something has changed. If it has only moved, the newest place is enough. */
function note() {
  const now = state();
  if (pending.length && same(pending.at(-1), now)) pending[pending.length - 1] = now; else pending.push(now);
  wake();
  tell();
}

/** Tell the Raspberry Pi, and now and then also what stays, because it lets go of everything that nobody talks about. */
async function tell() {
  if (telling) return;
  telling = true;
  try {
    for (;;) {
      if (!pending.length) {
        if (!last?.parts.length) break;
        await rest(AGAIN);
        if (!pending.length) pending.push(last);
      }
      const gone = Date.now() - said, moves = pending.length === 1 && pending[0] !== last && same(pending[0], last);
      if (moves && gone < PACE) { await rest(PACE - gone); continue; }
      if (gone < BRIEF && last?.parts.some((part) => !pending[0].parts.includes(part))) await wait(BRIEF - gone);
      last = pending.shift();
      said = Date.now();
      const words = { ...last.words };
      if (words.mouse) { words.mouse = { ...words.mouse, wheel: Math.max(-20, Math.min(20, mouse.wheel)) }; mouse.wheel = 0; }
      const answer = await askAgain("hold", words);
      full(answer === false);
      if (answer?.lost) without(answer.lost, layout?.secret);
    }
  } catch {
    if ([last, ...pending].some((one) => one?.words.keys?.length)) unsure("Not every letter has arrived.");
    pending.length = 0;
    last = null;
  } finally { telling = false; }
}
let crowded = false;
function full(is) {
  if (is !== crowded) hint(is ? "Four phones have a controller already, so this one cannot press anything." : "", 0);
  crowded = is;
}

/* Nothing is sent off that somebody has not written in full. After a letter was lost, the next Enter only asks. */
let doubt = "", again = false;
function unsure(why) {
  doubt = why;
  hint(`${why} Look at the picture before you go on.`, 8000);
  for (const { parts, words } of pending) if (words.keys?.includes("Enter")) { parts.splice(parts.indexOf("key Enter"), 1); words.keys = words.keys.filter((name) => name !== "Enter"); }
}
function without(lost, secret) { unsure(secret ? "The keyboard of the Raspberry Pi does not have all of these letters." : `The keyboard of the Raspberry Pi has no ${[...new Set(lost)].join(" ")}.`); }
/** Whether Enter may go out. */
function sure() {
  if (doubt) hint(`${doubt} If the text in the picture is right, press Enter again.`, 8000); else if (again) hint("", 0);
  again = Boolean(doubt);
  doubt = "";
  return !again;
}

/** Linux needs a moment for a new device, and the first press would be lost. So they are there as soon as the page shows them, and stay as long as it does. */
function greet() {
  if (document.hidden || !active()) return;
  const had = uses.pads;
  uses.glass ||= matchMedia("(any-pointer: coarse)").matches && mode !== "buttons";
  uses.pads = !pad.hidden && Boolean(pad.children.length) || pads > 0 || down.size > 0 || Object.keys(lean).length > 0 || here.has("keyboard") && !literal();     // otherwise this would be one more player that nobody plays
  uses.keys ||= writes();
  if (had || uses.glass || uses.pads || uses.keys || uses.mouse) note();
}
setInterval(greet, AWAKE);
const active = () => !$("look").hidden && hands;

function press(who, words) {
  if (words.length) down.set(who, words); else if (!down.delete(who)) return;
  uses.pads = true;
  note();
  const on = new Set(held());
  for (const part of document.querySelectorAll("#pad [data-key], #pad [data-way], #extra [data-key]")) part.classList.toggle("on", (part.dataset.key || part.dataset.way).split("+").every((word) => on.has(word)));
}

/** ``x`` and ``y``: how far a stick leans, 1 for as far as it goes. */
function push(name, x, y) {
  const far = Math.hypot(x, y), most = Math.max(1, far);
  if (far < 0.08) { if (!lean[name]) return; delete lean[name]; } else lean[name] = [Math.round(x / most * 100) / 100, Math.round(y / most * 100) / 100];
  uses.pads = true;
  note();
}

/** Let go of everything, for example because the buttons change. */
function loose() {
  fingers.clear();
  for (const who of [...down.keys()]) press(who, []);
  for (const name of Object.keys(lean)) push(name, 0, 0);
  typed.clear();
  mouse.down.clear();
  for (const name of Object.keys(glass)) delete glass[name];
  if (last?.parts.length) note();
}

/* ---------- the controls on the glass ---------- */
let layout = null, shown = "";        // what the Raspberry Pi has asked for, and what has been built
const CROSS = { y: [0.5, 0.185], x: [0.185, 0.5], b: [0.815, 0.5], a: [0.5, 0.815] };
const SHAPES = {
  up: "M35 3h30a4 4 0 0 1 4 4v27L50 50 31 34V7a4 4 0 0 1 4-4z", down: "M35 97h30a4 4 0 0 0 4-4V66L50 50 31 66v27a4 4 0 0 0 4 4z",
  left: "M3 35v30a4 4 0 0 0 4 4h27l16-19-16-19H7a4 4 0 0 0-4 4z", right: "M97 35v30a4 4 0 0 1-4 4H66L50 50l16-19h27a4 4 0 0 1 4 4z",
};
const ARROWS = { up: "M50 11l9 13H41z", down: "M50 89l9-13H41z", left: "M11 50l13-9v18z", right: "M89 50l-13-9v18z" };

function element(name, properties = {}, ...inside) {
  const made = document.createElement(name);
  for (const [key, value] of Object.entries(properties)) if (key === "data") Object.assign(made.dataset, value); else made[key] = value;
  made.append(...inside.filter(Boolean));
  return made;
}
function drawing(tag, facts) {
  const made = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(facts)) made.setAttribute(name, value);
  return made;
}
function cross() {
  const picture = drawing("svg", { viewBox: "0 0 100 100", "aria-hidden": "true" });
  for (const way of Object.keys(SHAPES)) {
    const part = drawing("g", { "data-way": way });
    part.append(drawing("path", { d: SHAPES[way] }), drawing("path", { d: ARROWS[way], class: "arrow" }));
    picture.append(part);
  }
  const box = element("div", { className: "cross" }, picture);
  box.setAttribute("aria-label", "Directions");
  return box;
}
const stick = (name, as) => element("div", { className: "stick", data: { stick: name, as } }, element("b"));
/** The display speaks of the letters of a controller. So they stand above a word, but not above the names that a console has for its buttons. */
const LETTERS = { a: "A", b: "B", x: "X", y: "Y", lb: "LB", rb: "RB", lt: "LT", rt: "RT" };
const button = (key, buttons, words = false) => element("button", { type: "button", tabIndex: -1, data: { key } },
  buttons[key].length > (LETTERS[key]?.length ?? 99) && (words || !SIGNS[buttons[key]]) && !/^L[1-3]$|^R[1-3]$/.test(buttons[key]) && element("small", { textContent: LETTERS[key] }), SIGNS[buttons[key]] && (!words || buttons[key].length < 2) ? sign(buttons[key]) : element("b", { textContent: buttons[key] }));
/** The four of a PlayStation, because a font makes each of them as large as it likes, and a word that is too long for a round button. */
const SIGNS = { Favorite: "M12 3.6l2.5 5.4 5.9.7-4.4 4 1.2 5.8-5.2-2.9-5.2 2.9L8 13.7l-4.4-4 5.9-.7z", "\u2715": "M5.5 5.5l13 13M18.5 5.5l-13 13", "\u25cb": "M12 4.5a7.5 7.5 0 1 0 .01 0z", "\u25a1": "M5.5 5.5h13v13h-13z", "\u25b3": "M12 4.2l8 14H4z" };
function sign(name) {
  const picture = drawing("svg", { viewBox: "0 0 24 24", "aria-label": { "\u2715": "Cross", "\u25cb": "Circle", "\u25a1": "Square", "\u25b3": "Triangle" }[name] || name });
  picture.append(drawing("path", { d: SIGNS[name] }));
  return picture;
}

/** Where the main buttons are, as [name, across, down, size], in parts of the height. ``wide``: how wide all of them are. */
function places({ buttons, rows }) {
  if (rows.length) {
    const most = Math.max(...rows.map((row) => row.length)), wide = most > 3 ? 1.35 : most > 2 ? 1.18 : 1, step = Math.min(wide / most, 1 / rows.length), size = Math.min(step * 0.92, 0.46);
    return { wide, found: rows.flatMap((row, down) => row.map((key, across) => [key, wide / 2 + (across - (row.length - 1) / 2) * step, 0.5 + (down - (rows.length - 1) / 2) * step * 1.06, size])) };
  }
  const main = Object.keys(CROSS).filter((key) => buttons[key]);
  if (main.length === 1) return { wide: 1, found: [[main[0], 0.55, 0.5, 0.6]] };
  if (main.length === 2 && buttons.a && buttons.b) return { wide: 1, found: [["b", 0.75, 0.3, 0.47], ["a", 0.27, 0.68, 0.47]] };
  return { wide: 1, found: main.map((key) => [key, ...CROSS[key], 0.37]) };
}

/** How large the controls of a layout are if the cross is as large as ``size``, as [across, high]. */
const TOPS = ["lt", "lb", "rb", "rt"], TOP = 50, GAP = 12, TOOLS = 52;        // pixels: a row of small buttons above the others, what is free around them, and the bar
const takes = ({ buttons, way, look }, size, beside) => { const top = TOPS.some((key) => buttons[key]), two = way === "both" || look; return [Math.max(size, top && !(beside && !two) ? 128 : 0), size * (two ? 1.72 : 1) + (top ? TOP : 0)]; };

/** How the picture and the controls share the glass. "up": the controls are below it. "over": this device lies on its side, the picture fills it, and the controls lie on
    its corners. That is for games. A menu has something to read everywhere, so there the picture is smaller, with the controls below it ("low") or on both sides ("beside"),
    wherever that leaves more of it. */
function share(wanted) {
  if ($("look").hidden || !lying.matches) return "up";
  if (!wanted?.menu || mode !== "both") return "over";
  if (pad.hidden) return "low";
  const { clientWidth: across, clientHeight: high } = $("look"), most = (high - TOOLS) * 16 / 9;
  const low = Math.min(across, most - (takes(wanted, LOW)[1] + 2 * GAP) * 16 / 9), beside = Math.min(across - (wanted.way || wanted.look ? 2 : 1) * (takes(wanted, slim(across), true)[0] + 2 * GAP), most);
  return low >= beside ? "low" : "beside";
}
const BEHIND = "Touch the small line at the top for Home, the sound and more.";
const LOW = 150, slim = (across) => Math.max(96, Math.min(150, across * 0.135));

function build() {
  const wanted = every() ? EVERYTHING : layout, how = share(wanted), lay = document.body.classList.contains("over");
  for (const [name, is] of Object.entries({ over: how === "over", flat: how === "low" || how === "beside", low: how === "low", beside: how === "beside" })) document.body.classList.toggle(name, is);
  if (how === "over" && !lay) peek(5000); else if (how !== "over" && $("line").textContent === BEHIND) hint("", 0);        // the bar begins to lie on the picture, or does not any more
  const stickly = localStorage.getItem("stick") === "yes", over = how === "over" || how === "beside", text = JSON.stringify([{ ...wanted, secret: false }, stickly, how]);        // a password changes the line for typing and no button
  if (!wanted || text === shown) return;
  shown = text;
  loose();
  const { buttons, way, look, rows } = wanted, { wide, found } = way || look ? places(wanted) : { wide: 1, found: [] }, inside = new Set([...rows.flat(), ...found.map(([key]) => key)]);
  const some = (kind, keys) => { const here = keys.filter((key) => buttons[key] && !inside.has(key)); return here.length && element("div", { className: `group ${kind}` }, ...here.map((key) => button(key, buttons))); };
  /* Beside a menu there is room for a list of words, and round buttons would be too small for a thumb. */
  const lone = how === "beside" && !way && !look, four = [...lone ? Object.keys(buttons).filter((key) => !CROSS[key]) : [], "y", "x", "b", "a"].filter((key) => buttons[key]);
  const stacked = lone || how === "beside" && !look && !rows.length && (four.length > 2 || four.some((key) => buttons[key].includes(" ")));
  const face = stacked ? element("div", { className: "group stack" }, ...four.map((key) => button(key, buttons, true))) : found.length && element("div", { className: "group face" }, ...found.map(([key, across, high, size]) => {
    const made = button(key, buttons), longest = Math.max(...buttons[key].split(" ").map((word) => word.length));
    for (const [name, value] of [["--x", across], ["--y", high], ["--d", size], ["--f", Math.min(buttons[key].includes(" ") ? 0.24 : 0.36, 1.3 / Math.max(longest, buttons[key].length / 2))]]) made.style.setProperty(name, value);
    return made;
  }));
  const directions = way === "cross" ? [stickly ? stick("left", "ways") : cross()] : way === "stick" ? [stick("left", "lean")] : way === "both" ? [cross(), stick("left", "lean")] : [];
  /* Upright, the small ones stand in a row below. On its side there is no place in the middle: Select is above the cross, Start above the buttons, and the rest is in the bar. */
  const sides = way || look || lone, small = ["b", "a", "x", "y", "lt", "lb", "rb", "rt", "select", "start", "ls", "rs", ...Object.keys(buttons).filter((key) => key.includes("+"))].filter((key) => !sides || !LETTERS[key]);
  document.body.classList.toggle("lone", lone);
  const beside = over && sides && !lone, extra = over && !lone && some("pills", small.filter((key) => !beside || key !== "select" && key !== "start"));
  const pills = !over && some("pills", small);
  $("extra").replaceChildren(...[extra].filter(Boolean));
  const left = [beside && some("pills", ["select"]), sides && !lone && some("top", ["lt", "lb"]), ...directions], right = [beside && some("pills", ["start"]), sides && !lone && some("top", ["rb", "rt"]), face, look && stick("right", "lean")];
  const turn = how === "up" && !sides && element("p", { className: "turn", textContent: "Touch the picture. It is larger when you turn this device on its side." });
  pad.replaceChildren(...[turn,
    left.some(Boolean) && element("div", { className: "side left" }, ...left), pills, right.some(Boolean) && element("div", { className: "side right" }, ...right),
  ].filter(Boolean));
  pad.style.setProperty("--wide", wide);
  pad.dataset.stories = way === "both" || look ? "2" : directions.length || face ? "1" : "0";
  pad.dataset.tops = pad.querySelector(".top") ? "1" : "0";
  pad.dataset.wide = wide;
  document.body.classList.toggle("gripped", Boolean(sides && !lone && playing));
  arrange();
  stay();
}

/** In a film, the buttons on the picture go when nobody has touched them for a while. */
let leaving = 0;
function stay() {
  document.body.classList.remove("still");
  clearTimeout(leaving);
  if (layout?.film && document.body.classList.contains("over")) leaving = setTimeout(() => { if (down.size) stay(); else document.body.classList.add("still"); }, CALM);
}
/* The tap that brings them back does nothing else. */
document.addEventListener("pointerdown", (event) => {
  const was = document.body.classList.contains("still");
  stay();
  if (was && event.target === video && event.pointerType !== "mouse") { event.stopPropagation(); event.preventDefault(); peek(); }
}, true);

/** How large it all is. ``--s`` is the size of the cross, and everything else goes with it. */
function arrange() {
  if (pad.hidden || !pad.children.length) return;
  const { clientWidth: across, clientHeight: high } = pad, stories = Number(pad.dataset.stories), wide = Number(pad.dataset.wide), is = (name) => document.body.classList.contains(name), over = is("over"), beside = is("beside");
  const tops = Number(pad.dataset.tops) * (beside && stories < 2 ? 2 : 1), pills = !is("low") && pad.querySelector(".pills") ? 1 : 0, parts = 0.72 * (stories > 1) + (stories > 0);       // a second story is a stick, and smaller than a cross
  const room = (tight) => (high - (tops + pills) * (tight ? 46 : 58) - (over || beside ? 0 : tight ? 14 : 28) - (stories > 1) * (tight ? 8 : 16)) / Math.max(1, parts);
  const most = over ? Math.min(across * 0.2, 240) : beside ? slim(across) : is("low") ? LOW : Math.min((across - 48) / (1 + wide), 250), tight = !is("low") && room(false) < Math.min(most, 150);
  pad.classList.toggle("tight", tight);
  const size = Math.max(84, Math.floor(is("low") ? most : Math.min(most, room(tight))));
  pad.style.setProperty("--s", `${size}px`);
  $("look").style.setProperty("--column", `${Math.max(size * Math.max(1, wide), tops === 1 ? 128 : 0) + 2 * GAP}px`);
  const under = pad.getBoundingClientRect().top + TOOLS;       // the bar lies on the picture, and on whatever reaches as far up
  for (const one of pad.querySelectorAll(".pills")) one.classList.toggle("under", over && one.getBoundingClientRect().top < under);
  const stack = pad.querySelector(".stack");
  if (!stack?.children) return;
  const others = [...stack.parentElement?.children || []].reduce((sum, one) => sum + (one === stack ? 0 : one.offsetHeight + GAP), 0);
  pad.style.setProperty("--k", `${Math.max(30, Math.min(46, Math.floor((high - others) / stack.children.length) - 6))}px`);
}
addEventListener("resize", () => { build(); arrange(); });

/** Where a finger is on a part, from -1 to 1. */
function place(part, event) {
  const box = part.getBoundingClientRect();
  return [(event.clientX - box.left) / box.width * 2 - 1, (event.clientY - box.top) / box.height * 2 - 1];
}

/** Which directions a finger on the cross means. Between two of them it means both. */
function ways([x, y], least = 0.16) {
  const found = [];
  if (Math.hypot(x, y) < least) return found;
  if (Math.abs(x) > Math.abs(y) * 0.45) found.push(x < 0 ? "left" : "right");
  if (Math.abs(y) > Math.abs(x) * 0.45) found.push(y < 0 ? "up" : "down");
  return found;
}

/** Which buttons a finger means: the nearest one, also from beside it. Between two of them it means both, in a game. */
function near(group, event) {
  const found = [...group.children].map((one) => {
    const box = one.getBoundingClientRect(), half = Math.min(box.width, box.height) / 2;
    const beside = Math.max(0, Math.abs(event.clientX - box.left - box.width / 2) - box.width / 2 + half), above = Math.max(0, Math.abs(event.clientY - box.top - box.height / 2) - box.height / 2 + half);
    return { keys: one.dataset.key.split("+"), far: Math.hypot(beside, above) / half };
  }).sort((one, other) => one.far - other.far);
  if (!found.length || found[0].far > 2.2) return [];
  return group.classList.contains("face") && playing && found[1]?.far < 1.35 ? [...found[0].keys, ...found[1].keys] : found[0].keys;
}

const fingers = new Map();      // what each finger does: a function for when it moves, and one for when it goes
function finger(part, begin) {
  part.addEventListener("pointerdown", (event) => {
    const does = event.button ? null : begin(event);
    if (!does) return;
    event.preventDefault();
    try { part.setPointerCapture(event.pointerId); } catch { /* it has just gone */ }
    fingers.set(event.pointerId, does);
  });
  part.addEventListener("pointermove", (event) => fingers.get(event.pointerId)?.move?.(event));
  for (const end of ["pointerup", "pointercancel", "lostpointercapture"]) part.addEventListener(end, (event) => {
    const does = fingers.get(event.pointerId);
    fingers.delete(event.pointerId);
    does?.end();
  });
  part.addEventListener("contextmenu", (event) => event.preventDefault());
  part.addEventListener("touchstart", (event) => event.preventDefault(), { passive: false });        // no magnifier, no zoom, no way back over the edge of an iPhone
}

for (const part of [pad, $("extra")]) finger(part, (event) => {
  const group = event.target.closest(".group"), crossing = event.target.closest(".cross"), leaning = event.target.closest(".stick"), who = event.pointerId;
  const holds = (words) => { if (words.join() !== (down.get(who) || []).join()) { if (words.length) navigator.vibrate?.(8); press(who, words); } };
  if (group || crossing) {
    const move = (now) => { const words = group ? near(group, now) : ways(place(crossing, now)); if (group || words.length) holds(words); };
    move(event);
    return { move, end: () => press(who, []) };
  }
  if (!leaning) return null;
  const { stick: name, as } = leaning.dataset, knob = leaning.firstChild;
  const lay = ([x, y]) => {
    const most = Math.max(1, Math.hypot(x, y));
    knob.style.translate = `${x / most * 60}% ${y / most * 60}%`;
    if (as === "ways") holds(ways([x, y], 0.35)); else push(name, x, y);
  };
  const move = (now) => lay(place(leaning, now).map((far) => far / 0.7));
  move(event);
  return { move, end: () => { lay([0, 0]); press(who, []); } };
});

/* ---------- the picture ---------- */
/** Where somebody points in the picture, from 0 to 1. It may have black edges, and those do not count. */
function spot(event) {
  const box = video.getBoundingClientRect(), wide = video.videoWidth || 16, high = video.videoHeight || 9, size = Math.min(box.width / wide, box.height / high);
  return [(event.clientX - box.left - box.width / 2) / (wide * size) + 0.5, (event.clientY - box.top - box.height / 2) / (high * size) + 0.5];
}
const inside = (places) => places.map((part) => Math.round(Math.max(0, Math.min(1, part)) * 10000) / 10000);
const outside = (places) => places.some((part) => part < 0 || part > 1);

/* A finger on the picture is a finger on the display, and a mouse there is a mouse. */
finger(video, (event) => {
  if (!hands || event.pointerType === "mouse") return null;
  wanted();
  const name = String(Math.abs(event.pointerId)), at = spot(event), put = (places) => { uses.glass = true; if (places) glass[name] = inside(places); else delete glass[name]; note(); };
  if (outside(at)) return null;
  put(at);
  return { move: (now) => put(spot(now)), end: () => put(null) };
});

const MICE = ["left", "middle", "right"];
function point(event) {
  if (event.pointerType !== "mouse" || !active()) return;
  const at = spot(event);
  if (outside(at) && !mouse.down.size) return;
  uses.mouse = true;
  mouse.at = inside(at);
  const now = new Set(MICE.filter((_, bit) => event.buttons >> [0, 2, 1][bit] & 1));
  mouse.down = now;
  note();
}
for (const what of ["pointermove", "pointerdown", "pointerup"]) video.addEventListener(what, (event) => {
  if (what === "pointerdown" && event.pointerType === "mouse") { event.preventDefault(); video.setPointerCapture(event.pointerId); }
  point(event);
});
let turned = 0;
video.addEventListener("wheel", (event) => {
  if (!active() || !uses.mouse) return;
  event.preventDefault();
  turned -= event.deltaY * [1, 33, 400][event.deltaMode] / 100;        // a touchpad tells very small parts of a step
  const steps = Math.trunc(turned);
  if (steps) { turned -= steps; mouse.wheel += steps; note(); }
}, { passive: false });

/* ---------- a keyboard at this device ---------- */
const KEYS = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "a", Escape: "b", Backspace: "b", x: "x", y: "y", q: "lb", e: "rb", 1: "lt", 3: "rt", Tab: "select", " ": "start" };
const CALLED = { a: "Enter", b: "Esc", x: "X", y: "Y", lb: "Q", rb: "E", lt: "1", rt: "3", select: "Tab", start: "Space" };
const word = (event) => KEYS[event.key.length === 1 ? event.key.toLowerCase() : event.key];
/** Whether the letters themselves are wanted, because somebody writes, or because the app is one for a mouse or a finger. */
const literal = () => layout && (layout.typing || !layout.way);
const writes = () => literal() && (here.has("keyboard") || here.has("mouse"));          // where a mouse is, there is a keyboard
const elsewhere = (event) => !active() || document.querySelector("dialog[open]") || event.target.closest?.("button, a, summary, input");

addEventListener("keydown", (event) => {
  if (elsewhere(event) || !event.code) return;                // the keyboard on the glass of a phone has no codes
  has("keyboard");
  if (event.ctrlKey && !literal() || event.metaKey) return;
  if (literal()) {
    event.preventDefault();
    uses.keys = true;
    if (event.key === "Enter" && !event.repeat && !sure()) return;
    if (!event.repeat) { typed.set(event.code, event.key); note(); }
  } else if (word(event)) {
    event.preventDefault();
    if (!event.repeat) press(event.code, [word(event)]);
  }
});
addEventListener("keyup", (event) => {
  if (typed.delete(event.code)) note();
  if (down.has(event.code)) press(event.code, []);
});
addEventListener("blur", loose);

/** What the keys do, for the line below the picture. */
function explain() {
  if (literal()) return "The keyboard and the mouse of this computer work here like those of the Raspberry Pi.";
  const words = Object.entries(layout?.buttons || {}).filter(([key]) => CALLED[key]).map(([key, label]) => `${CALLED[key]}: ${label}`);
  return `Keys: arrows${words.length ? `, ${words.join(", ")}` : ""}`;
}

/* ---------- the keyboard of a phone ---------- */
/* There are some letters in the field before anybody writes, so that a phone also tells when somebody deletes. */
const plain = $("type"), FILL = "\u200b".repeat(8), ONCE = 24;
let type = plain, cover = null;          // the line that somebody writes into, and what is around the one for a password while there is one
let before = FILL, letters = Promise.resolve();
let failed = 0;                 // how often something was lost on the way. What somebody wrote before that is not sent any more
function write(text) {
  const mine = failed, secret = Boolean(cover);
  for (let from = 0; from < text.length; from += ONCE) letters = letters.then(async () => {
    const part = text.slice(from, from + ONCE);
    if (mine !== failed || part === "\n" && !sure()) return;
    const { good, lost } = await askAgain("write", { text: part });
    if (!good) throw new No("nobody hears it");
    if (!lost) return;
    for (const letter of lost) type.value = type.value.replaceAll(letter, "");          // the field shows what is in the picture
    before = type.value;
    dot();
    without(lost, secret);
  }).catch(() => {
    failed += 1;
    if (document.activeElement === type) fill();
    unsure("Not every letter has arrived.");
  });
}
const wide = (text) => [...text].reduce((sum, letter) => sum + (letter === "\u2026" ? 3 : 1), 0);          // how many letters that is at the Raspberry Pi
function compare() {
  const now = type.value;
  let same = 0;
  while (same < now.length && now[same] === before[same]) same += 1;
  const text = "\b".repeat(wide(before.slice(same))) + now.slice(same).replaceAll("\u200b", "");
  before = now;
  if (text) write(text);
  if (now.length < 3 || !now.startsWith("\u200b")) fill(); else dot();
}
function fill() { type.value = before = FILL; type.setSelectionRange(FILL.length, FILL.length); dot(); }
function hears(one) {
  one.addEventListener("input", () => { if (one === type) compare(); });
  one.addEventListener("focus", () => { fill(); document.body.classList.add("writing"); fitScreen(); });
  one.addEventListener("blur", () => { document.body.classList.remove("writing"); one.value = ""; before = FILL; dot(); fitScreen(); });
}
hears(plain);

/* A password has a line of its own. There a phone hides what somebody types, learns nothing and offers nothing. The line is made
   when a password is wanted, and thrown away with all that was in it when it is not wanted any more. An ordinary line that only
   changes its kind would not do: a phone looks at the kind when the line is touched, and its keyboard may be open already. */
function hide(secret) {
  if (secret === Boolean(cover)) return;
  const old = cover, writing = document.activeElement === type;
  if (secret) {
    if (doubt) unsure("Not every letter has arrived.");         // a message from before may name one
    type = Object.assign(document.createElement("input"), { type: "password", id: "secret", placeholder: "Touch here to type", enterKeyHint: "done", spellcheck: false });
    for (const [name, value] of Object.entries({ "aria-label": "Type the password here", autocomplete: "one-time-code", autocapitalize: "off", autocorrect: "off" })) type.setAttribute(name, value);      // "one-time-code": nothing that is saved fits here, and nothing gets saved
    cover = Object.assign(document.createElement("span"), { className: "secret" });
    cover.append(type, Object.assign(document.createElement("span"), { className: "dots", ariaHidden: "true" }));
    hears(type);
  } else {
    type = plain;
    cover = null;
  }
  $("strip").prepend(cover || plain);
  if (writing) type.focus();            // first the new one, so that the keyboard of a phone stays open
  if (old) old.firstChild.value = ""; else plain.value = "";
  (old || plain).remove();              // Enter sends nothing off while there are two lines
}
/** The browser would also draw a dot for each letter that is there before anybody writes. So its dots cannot be seen, and these are ours. */
function dot() {
  if (!cover) return;
  const dots = cover.children[1];
  dots.textContent = "\u2022".repeat([...type.value.replaceAll("\u200b", "")].length);
  dots.scrollLeft = dots.scrollWidth;
}
$("strip").onsubmit = (event) => { event.preventDefault(); write("\n"); fill(); };
$("strip-off").addEventListener("pointerdown", (event) => event.preventDefault());       // the field would lose the keyboard before this has been pressed
$("strip-off").onclick = () => { asksText = false; type.blur(); strip(); };
let asksText = false, gave = false;        // whether somebody has chosen the keyboard in the menu, and whether the strip is there because a text is wanted
function strip() {
  const wants = active() && mode !== "picture" && (asksText || Boolean(layout?.typing) && glassy());
  hide(wants && Boolean(layout?.secret));
  $("strip").hidden = !wants;
  $("strip").classList.toggle("asked", asksText);
  if (!wants && document.activeElement === type) type.blur();
  if (gave !== wants) { gave = wants; uses.keys = wants; greet(); arrange(); } else if (!uses.keys && writes()) greet();
}

/** The keyboard of a phone covers a part of the page, and the rest has to do. */
function fitScreen() {
  const view = self.visualViewport;
  document.documentElement.style.setProperty("--high", view && document.body.classList.contains("writing") ? `${Math.round(view.height)}px` : "100dvh");
  if (view && document.body.classList.contains("writing")) scrollTo(0, 0);
  arrange();
}
self.visualViewport?.addEventListener("resize", fitScreen);

/* ---------- a controller at this device ---------- */
const STANDARD = ["a", "b", "x", "y", "lb", "rb", "lt", "rt", "select", "start", "ls", "rs", "up", "down", "left", "right", "home"];
const HAT = [["up"], ["right", "up"], ["right"], ["down", "right"], ["down"], ["down", "left"], ["left"], ["left", "up"]];
let pads = 0;                   // how many there are
/** What one of them says. Browsers know most of them. For the others, this is the order that they have most of the time. */
function read(one) {
  const words = one.buttons.map((part, number) => (part.value > 0.4 ? STANDARD[number] : "")).filter(Boolean);
  if (one.mapping !== "standard" && one.axes.length > 9 && Math.abs(one.axes[9]) <= 1.01) words.push(...HAT[Math.round((one.axes[9] + 1) * 3.5)]);
  return words;
}
function listen() {
  const found = [...(navigator.getGamepads?.() || [])].filter((one) => one?.connected && one.buttons.length > 3);
  if (found.length !== pads) { pads = found.length; has("controller", pads > 0); }
  if (!found.length) {          // it is gone, and may have held something
    press("pad", []);
    for (const name of sticks) push(name, 0, 0);
    sticks.clear();
    return;
  }
  requestAnimationFrame(listen);
  if (!active()) return;
  const words = [...new Set(found.flatMap(read))].sort();
  if (words.join() !== (down.get("pad") || []).join()) press("pad", words);
  for (const [name, at] of [["left", 0], ["right", 2]]) {
    const [x, y] = found.map((one) => [one.axes[at] || 0, one.axes[at + 1] || 0]).sort((one, other) => Math.hypot(...other) - Math.hypot(...one))[0], still = Math.hypot(x, y) < 0.12, old = lean[name] || [0, 0];
    if (still ? sticks.has(name) : Math.hypot(x - old[0], y - old[1]) > 0.02) push(name, still ? 0 : x, still ? 0 : y);
    if (still) sticks.delete(name); else sticks.add(name);
  }
}
const sticks = new Set();       // those that such a controller moves
addEventListener("gamepadconnected", () => { if (!pads) listen(); });

/* ---------- whether the controls are on the glass ---------- */
let mode = "both", hands = false, playing = "", chosen = false;       // chosen: somebody wants the controls although there is something else, until that changes
let real = [];                  // what people hold at the Raspberry Pi
const here = new Set(matchMedia("(pointer: fine)").matches ? ["mouse"] : []);         // and at this device. "nothing": somebody has put the controls away, to see more of the picture
const every = () => localStorage.getItem("all") === "yes";
const NAMES = { controller: "A controller", keyboard: "A keyboard", mouse: "A mouse", touch: "A touch screen", remote: "The remote control of the TV" };

/** Whether nobody needs them, because there is something better. */
const spare = () => mode === "both" && !chosen && (real.length > 0 || here.size > 0);
const glassy = () => mode === "buttons" || mode === "both" && !spare();

/** Something is at this device, or not any more. */
function has(what, there = true) {
  if (here.has(what) === there) return;
  if (there) here.add(what); else here.delete(what);
  here.delete("nothing");
  chosen = false;
  fit(there ? what : "");
}

/** Somebody has touched the picture, and so has a finger for the controls. */
function wanted() {
  const other = here.delete("keyboard") | here.delete("mouse");
  if (here.has("nothing") || !spare() && !other) return;
  chosen = real.length > 0 || here.size > 0;
  hint("", 0);
  fit();
}

/** ``now``: what people hold at the Raspberry Pi. */
function count(now) {
  if (now.join() === real.join()) return;
  const fresh = now.find((one) => !real.includes(one));
  real = now;
  here.delete("nothing");
  chosen = false;
  fit(fresh || "");
}

/** The picture with the controls, only the picture for one more display, or only the controls. */
function show(what) {
  mode = hands ? what : "picture";
  fit();
}

/** Put the controls on the glass or take them away. ``fresh``: what has just come instead of them. */
function fit(fresh = "") {
  const bare = !glassy() || !active();
  if (bare !== pad.hidden) loose();
  pad.hidden = bare;
  document.body.classList.toggle("pressing", !bare);
  document.body.classList.toggle("padonly", mode === "buttons");
  document.body.classList.toggle("swept", mode === "picture");
  $("glass").hidden = mode !== "both" || !hands;
  $("glass").setAttribute("aria-pressed", String(!bare));
  build();
  arrange();
  strip();
  greet();
  if (!spare()) hint("", 0); else if (fresh) hint(here.has(fresh) && fresh !== "controller" ? explain() : `${NAMES[fresh]} is there, so the buttons are gone. Touch the picture to see them.`, 7000);
}
$("glass").onclick = () => {
  here.delete("nothing");
  if (!pad.hidden && !real.length && !here.size) here.add("nothing");
  chosen = pad.hidden && spare();
  hint("", 0);
  $("glass").blur();
  fit();
};

document.addEventListener("pointermove", (event) => { if (event.pointerType === "mouse" && active()) has("mouse"); }, { passive: true });

let gone = 0;
/** A sentence below the picture, that goes away by itself. */
function hint(text, milliseconds) {
  clearTimeout(gone);
  $("line").textContent = text;
  $("line").hidden = !text;
  if (text && milliseconds) gone = setTimeout(() => hint("", 0), milliseconds);
}
