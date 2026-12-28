// Loads the world, and draws the panel beside the globe.
import { createAgent } from "./agent.js";
import { element, button } from "./element.js";
import { createLog } from "./log.js";
import { createMap } from "./map.js";
import { createPlan } from "./plan.js";
import { createBox, createFoot, verdict } from "./questions.js";
import { createWindows } from "./windows.js";

const panel = document.querySelector("#panel");
const dark = matchMedia("(prefers-color-scheme: dark)");
const themes = await (await fetch("theme.json")).json();
const theme = () => themes[dark.matches ? "dark" : "light"];
// Icons for kinds of file, by suffix. Those for analysed languages come with the world.
const icons = await (await fetch("icons/icons.json")).json();
const applyTheme = () => {
  for (const [name, colour] of Object.entries(theme())) {
    document.documentElement.style.setProperty(`--${name}`, colour);
  }
};
applyTheme();

let world, map;
const agent = createAgent();
const unreachable = document.querySelector("#unreachable");
agent.watch(unreachable, () => (unreachable.hidden = agent.reachable));
const windows = createWindows(document.body, (id, name) => openSource("id", id, name),
  (about, { term, path, rows }, code) =>
    createFoot(agent, about, where(term, path), code, rows, () => changesIn(about)));
let selected = null;
let lines = null; // between symbols, once traced
let moduleLines = []; // between modules, always shown
let status = "Tracing references…";
let writing = null; // the change being written in the panel: { id, nodes }

map = createMap("map", theme(), (id) => select(id, false));
dark.addEventListener("change", () => {
  applyTheme();
  map.setTheme(theme());
});
start().catch((error) => panel.replaceChildren(element("p", "error", error.message)));

async function start() {
  world = await get("/api/world");
  document.title = `${world.repository} · wdyd`;
  Object.assign(icons, world.icons);
  await map.ready;
  await map.setIcons(icons);
  Object.assign(agent, { world: world.id, compared: [world.from, world.to] });
  await agent.refresh();
  mark();
  agent.watch(panel, () => { // before any window, as they show what this works out
    if (!mark()) return;
    map.draw(world, focus());
    render();
  });
  createLog(agent, document.querySelector("#log"), shortName)();
  createPlan(windows, document.body, world, planReference);
  // After a reload, go back to what was selected: land may have moved since.
  const [kept, ...around] = recall();
  const found = [kept, ...around].find((id) => world.symbols[id]);
  if (found && found === kept) selected = kept;
  map.lookAt(found ? { ...firstView(), center: world.symbols[found].at } : firstView());
  map.draw(world, focus());
  render();
  try {
    const traced = await get(`/api/references?world=${world.id}`);
    for (const [id, update] of Object.entries(traced.symbols)) {
      Object.assign(world.symbols[id] ?? {}, update, { found: undefined });
    }
    world.removed = traced.removed;
    world.files = traced.files;
    mark();
    lines = traced.lines;
    moduleLines = traced.modules.map((line) => ({ ...line, module: true }));
    status = "";
  } catch (error) {
    status = `References could not be traced: ${error.message}`;
  }
  if (selected) select(selected, false);
  else {
    map.draw(world, focus());
    showLines();
    render();
  }
}

async function get(url) {
  const response = await fetch(url);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

// Start close in, so that the planet fills the window, over whatever most needs attention.
function firstView() {
  const all = Object.values(world.symbols);
  const [first] = ["red", "orange"].map((state) => all.find((s) => s.state === state))
    .filter(Boolean)
    .concat(all.filter((s) => s.place === "continent").sort((a, b) => b.size - a.size));
  // A globe at zoom z has a radius of about 81 * 2^z pixels.
  const zoom = Math.log2(Math.hypot(innerWidth, innerHeight) / 2 / 81) + 0.2;
  return { center: first ? first.at : [0, 15], zoom };
}

// The module a symbol is in, or the symbol itself if it is one.
function moduleOf(id) {
  while (world.symbols[id] && world.symbols[id].kind !== "container") id = world.symbols[id].parent;
  return id;
}

// Does `other` count as part of the selected place? A module's submodules are places of
// their own.
function partOf(other, id) {
  return world.symbols[id].kind === "container" ? moduleOf(other) === id : inside(other, id);
}

// Whether the selection's lines name this place. The selection is named already, and so is a
// module, by its badge.
const labelled = (id) => !partOf(id, selected) && world.symbols[id].kind !== "container";

// What the map shows. A selection hides whatever no reference joins to it: a selected module
// leaves only related modules; an object leaves only related objects, among the outlines of
// all the modules.
function focus() {
  const all = () => true;
  const view = { selected: (id) => selected !== null && partOf(id, selected),
                 land: all, coast: all, name: all };
  if (!selected || !lines) return view; // what is related is not yet known

  const ids = Object.keys(world.symbols);
  const ends = relationships(selected)
    .map((e) => (partOf(e.source, selected) ? e.target : e.source));
  const linked = new Set(ends);
  const unnamed = (id) => !(linked.has(id) && labelled(id)); // or it would be named twice
  if (world.symbols[selected].kind === "container") {
    const modules = new Set([selected, ...ends.map(moduleOf)]);
    const shown = (id) => modules.has(moduleOf(id));
    return { ...view, land: shown, coast: shown, name: (id) => shown(id) && unnamed(id) };
  }
  // A related class brings its members; a related module brings only code of its own.
  const land = new Set(ids.filter((id) => inside(id, selected) || ends.some((end) =>
    id === end || (world.symbols[end].kind !== "container" && inside(id, end)))));
  // Keep the names of the classes around what is shown, and of every module.
  const names = new Set(ids.filter((id) => world.symbols[id].kind === "container"));
  for (let id of land) {
    for (; world.symbols[id] && !names.has(id); id = world.symbols[id].parent) names.add(id);
  }
  return { ...view, land: (id) => land.has(id), name: (id) => names.has(id) && unnamed(id) };
}

// The selection and what contains it, kept by the browser tab for the next reload.
const memory = () => `selected in ${world.repository}`;
const recall = () => JSON.parse(sessionStorage.getItem(memory()) ?? "[]");

function remember(id) {
  const chain = [];
  for (let at = id; world.symbols[at]; at = world.symbols[at].parent) chain.push(at);
  sessionStorage.setItem(memory(), JSON.stringify(chain));
}

function select(id, fly) {
  selected = id;
  remember(id);
  map.draw(world, focus());
  showLines();
  render();
  if (id && fly) map.flyTo(world.symbols[id]);
}

// The lines that join the selection to everything outside it.
function relationships(id) {
  return lines.filter((e) => partOf(e.source, id) !== partOf(e.target, id));
}

// With nothing selected, module lines and the lines of changed code show, and the map adds
// the rest between objects as you zoom in. A selection shows only its own.
function showLines() {
  if (!selected || !lines) {
    const objects = (lines ?? []).filter((e) => e.changed || e.objects)
      .map((e) => ({ ...e, detail: !e.changed }));
    map.showLines([...moduleLines, ...objects]);
    return;
  }
  const own = relationships(selected);
  const ends = {};
  for (const end of own.flatMap((e) => [e.source, e.target])) {
    if (labelled(end)) ends[end] = world.symbols[end];
  }
  map.showLines(own.map((e) => ({ ...e, focused: true })), ends);
}

function inside(id, ancestor) {
  while (world.symbols[id] && id !== ancestor) id = world.symbols[id].parent;
  return id === ancestor;
}

// Everything that can be accepted or need a change, as [[ID or file, what it is]].
function items() {
  return [...Object.entries(world.symbols), ...world.removed.map((s) => [s.id, s]),
          ...world.files.map((f) => [f.path, f])];
}

// Turn what the reader has dealt with blue. Returns whether anything changed.
function mark() {
  const { marks } = agent.review;
  let changed = false;
  for (const [id, item] of items()) {
    item.found ??= item.state; // as the server sent it
    const open = marks[id] === "requested" || marks[id] === "sent";
    const counts = open || (marks[id] && hasChanged(item));
    const label = !counts ? null : marks[id] === "accepted" ? "accepted" : "change requested";
    // A mark can change with no change of label, and the buttons depend on it.
    changed ||= item.seen !== marks[id];
    Object.assign(item, { state: counts ? "blue" : item.found, mark: label, seen: marks[id] });
  }
  return changed;
}

const hasChanged = (item) => item.found !== "grey" || world.removed.includes(item);

// What has changed at an ID or file, or inside it.
function changesIn(about) {
  const all = new Map(items());
  const within = (id) => {
    for (let at = id; at !== about; at = all.get(at).parent) {
      if (!all.has(at) || (all.get(at).kind ?? "container") === "container") return false;
    }
    return true;
  };
  return [...all].filter(([id, item]) => hasChanged(item) && within(id));
}

// Tells an agent where something is.
const where = (term, path) =>
  `${term} in ${path ?? "no file"}, comparing ${world.from} with ${world.to}`;

// Opens a window on a definition ("id") or a whole file ("file") and what has changed in it.
function openSource(kind, value, name) {
  windows.open(name,
    () => get(`/api/source?world=${world.id}&${kind}=${encodeURIComponent(value)}`), value);
}

// A name in the plan, followed by a link to its code. What is on the globe can also be gone to
// by its name.
function planReference(target) {
  const symbol = world.symbols[target];
  const removed = world.removed.find((s) => s.id === target);
  const [name, show] =
    symbol ? [shortName(target), symbol.file && (() => openSource("id", target, symbol.name))]
      : removed ? [target.split("/").pop(), () => openSource("id", target, removed.name)]
        : world.files.some((f) => f.path === target)
          ? [target, () => openSource("file", target, target)] : [];
  if (!name) return null;
  return element("span", "reference",
    symbol ? link(name, () => select(target, true)) : name,
    ...(show ? [" (", link("open code", show), ")"] : []));
}

function link(text, follow) {
  const node = element("span", "link", text);
  node.addEventListener("click", follow);
  return node;
}

// --- Panel -------------------------------------------------------------------------------

// The icon for a file's kind, if there is one. The kind is named when pointed at.
function icon(file) {
  const found = icons[file?.split(".").pop().toLowerCase()];
  if (!found) return null;
  const node = element("img", found.ink ? "icon ink" : "icon");
  Object.assign(node, { src: found.icon, alt: found.label, title: found.label });
  return node;
}

function badge(state, unreadable) {
  return element("span", `badge ${unreadable ? "unreadable" : state}`);
}

// A clickable entry in a list: badge, name, what kind of thing it is, and the reasons.
// `opens` marks an entry that opens a code window: its name is underlined, like a link.
// `verb` says how a related symbol is related, ahead of its name.
function entry(state, name, file, kind, reasons, onClick, unreadable, opens, verb) {
  const node = element("div", opens ? "entry opens" : "entry", badge(state, unreadable),
    verb ? element("span", "muted", `${verb} `) : null, element("span", "name", name), icon(file),
    element("span", "kind", kind),
    ...reasons.map((reason) => element("span", "reason", reason)));
  if (onClick) node.addEventListener("click", onClick);
  return node;
}

function section(title, nodes) {
  return nodes.length ? [element("h2", "", `${title} (${nodes.length})`), ...nodes] : [];
}

// A readable name: the ID without the folders that lead to it.
const shortName = (id) => (world.symbols[id] ? id.split("/").pop() : id);

function symbolEntry(id, reasons) {
  const symbol = world.symbols[id];
  return entry(symbol.state, shortName(id), symbol.file, symbol.term, reasons, () => select(id, true), symbol.unreadable);
}

// How each kind of reference reads from either end of it.
const VERBS = {
  calls: ["calls", "is called by"],
  uses: ["uses", "is used by"],
  imports: ["imports", "is imported by"],
  inherits: ["inherits from", "is inherited by"],
};

// The symbol at one `end` of a reference, "source" or "target", as seen from the other.
function relationEntry(edge, end) {
  const symbol = world.symbols[edge[end]];
  return entry(symbol.state, shortName(edge[end]), symbol.file, `${symbol.term} · line ${edge.line}`, [],
    () => select(edge[end], true), symbol.unreadable, false,
    VERBS[edge.kind][end === "target" ? 0 : 1]);
}

function render() {
  const symbols = Object.entries(world.symbols);
  const count = (test) => symbols.filter(([, s]) => test(s)).length;
  const counts = [
    ["red", "important", count((s) => s.state === "red")],
    ["orange", "changed", count((s) => s.state === "orange")],
    ["blue", "reviewed", count((s) => s.state === "blue")],
    ["grey", "unchanged", count((s) => s.state === "grey" && !s.unreadable)],
    ["unreadable", "unreadable", count((s) => s.unreadable)],
  ].filter(([key, , n]) => n || !["unreadable", "blue"].includes(key));

  const focused = document.activeElement; // drawing again must not interrupt writing
  panel.replaceChildren(
    element("p", "muted", `${world.from} → ${world.to}`),
    element("div", "counts", ...counts.map(([key, label, n]) =>
      element("span", "", badge(key, key === "unreadable"), `${n} ${label}`))),
    ...(status ? [element("p", "muted", status)] : []),
    ...(selected ? details(selected) : overview(symbols)),
  );
  if (writing?.nodes.includes(focused)) focused.focus();
}

function overview(symbols) {
  return [
    ...section("Important", symbols.filter(([, s]) => s.state === "red")
      .map(([id, s]) => symbolEntry(id, s.reasons))),
    ...section("Removed", [...world.removed]
      .sort((a, b) => (b.state === "red") - (a.state === "red"))
      .map((s) => entry(s.state, s.id.split("/").pop(), s.file, s.term, s.reasons,
        () => openSource("id", s.id, s.name), false, true))),
    ...section("Not on the globe", world.files.map((file) => entry(
      file.state,
      file.path,
      file.path,
      file.role,
      [[file.status, file.added === null ? "binary" : `+${file.added} −${file.deleted} lines`]
        .join(" · "), ...file.reasons],
      () => openSource("file", file.path, file.path),
      file.problem,
      true))),
  ];
}

// Accept or ask for a change to what is selected.
function decisions(id) {
  const symbol = world.symbols[id];
  if (writing?.id !== id) writing = null;
  const start = button("Request change", () => {
    const stop = () => {
      writing = null;
      render();
    };
    writing = { id, nodes: [
      ...createBox(agent, "What should change?", [["Add", "request"]],
        () => ({ about: id, where: where(symbol.term, symbol.file), quote: "" }), stop),
      button("Cancel", stop)] };
    render();
    writing.nodes[0].focus();
  });
  return element("div", "writing", verdict(agent, id, changesIn(id)),
    ...(writing ? writing.nodes : [start]));
}

function details(id) {
  const symbol = world.symbols[id];
  const crumbs = [];
  for (let parent = symbol.parent; world.symbols[parent]; parent = world.symbols[parent].parent) {
    const at = parent;
    const link = element("span", "", world.symbols[at].name);
    link.addEventListener("click", () => select(at, true));
    crumbs.unshift(link, " ", element("i", "", world.symbols[at].term), " › ");
  }
  const close = element("span", "close", "✕ back");
  close.addEventListener("click", () => select(null, false));
  const own = lines ? relationships(id) : [];
  const span = symbol.spans[0] ? `:${symbol.spans[0][0]}` : "";
  const where = element("span", "link", `${symbol.file}${span}`);
  where.addEventListener("click", () => openSource("id", id, symbol.name));
  return [
    element("h2", "", "Selected", close),
    element("p", "crumbs", ...crumbs),
    entry(symbol.state, symbol.name, symbol.file, [symbol.term, symbol.mark].filter(Boolean).join(" · "),
      symbol.reasons, () => map.flyTo(symbol), symbol.unreadable),
    element("p", "muted", ...(symbol.file ? [where, icon(symbol.file)] : ["folder"])),
    decisions(id),
    ...(lines === null ? [] : [
      ...section("Refers to", own.filter((e) => partOf(e.source, id))
        .map((e) => relationEntry(e, "target"))),
      ...section("Referred to by", own.filter((e) => partOf(e.target, id))
        .map((e) => relationEntry(e, "source"))),
    ]),
  ];
}
