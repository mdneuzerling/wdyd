// Loads the world, and draws the panel beside the globe.
import { createMap } from "./map.js";
import { createWindows } from "./windows.js";

const panel = document.querySelector("#panel");
const dark = matchMedia("(prefers-color-scheme: dark)");
const themes = await (await fetch("theme.json")).json();
const theme = () => themes[dark.matches ? "dark" : "light"];
const applyTheme = () => {
  for (const [name, colour] of Object.entries(theme())) {
    document.documentElement.style.setProperty(`--${name}`, colour);
  }
};
applyTheme();

let world, map;
const windows = createWindows(document.body);
let selected = null;
let lines = null; // between symbols, once traced
let moduleLines = []; // between modules, always shown
let status = "Tracing references…";

map = createMap("map", theme(), (id) => select(id, false), selectable);
dark.addEventListener("change", () => {
  applyTheme();
  map.setTheme(theme());
});
start().catch((error) => panel.replaceChildren(element("p", "error", error.message)));

async function start() {
  world = await get("/api/world");
  document.title = `${world.repository} · Terra Cognita`;
  await map.ready;
  // After a reload, go back to what was selected: land may have moved since.
  const [kept, ...around] = recall();
  const found = [kept, ...around].find((id) => world.symbols[id]);
  if (found === kept && selectable(kept)) selected = kept;
  map.lookAt(found ? { ...firstView(), center: world.symbols[found].at } : firstView());
  map.draw(world, selected);
  render();
  try {
    const traced = await get(`/api/references?world=${world.id}`);
    for (const [id, update] of Object.entries(traced.symbols)) {
      Object.assign(world.symbols[id] ?? {}, update);
    }
    world.removed = traced.removed;
    world.files = traced.files;
    lines = traced.lines;
    moduleLines = traced.modules.map((line) => ({ ...line, module: true }));
    status = "";
  } catch (error) {
    status = `References could not be traced: ${error.message}`;
  }
  map.draw(world, selected);
  if (selected) select(selected, false);
  else {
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

// Continents are mostly frames for other places. They can be selected only when code of
// their own, such as an import, has something to report.
function selectable(id) {
  const symbol = world?.symbols[id];
  return Boolean(symbol) && (symbol.kind !== "container" || symbol.state !== "grey" || symbol.unreadable);
}

// Selects a place if it has anything to show, and otherwise just goes there.
function visit(id) {
  if (selectable(id)) select(id, true);
  else map.flyTo(world.symbols[id]);
}

// Does `other` count as part of the selected place?
function partOf(other, id) {
  return world.symbols[id].kind === "container" ? other === id : inside(other, id);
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
  map.draw(world, selected);
  showLines();
  render();
  if (id && fly) map.flyTo(world.symbols[id]);
}

// The lines that join the selection to everything outside it.
function relationships(id) {
  return lines.filter((e) => partOf(e.source, id) !== partOf(e.target, id));
}

// Module lines always show. With nothing selected, so do the lines of changed code, and
// the map adds the rest between objects as you zoom in. A selection shows only its own.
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
    if (!partOf(end, selected)) ends[end] = world.symbols[end]; // the selection is named already
  }
  map.showLines([...moduleLines, ...own.map((e) => ({ ...e, focused: true }))], ends);
}

function inside(id, ancestor) {
  while (world.symbols[id] && id !== ancestor) id = world.symbols[id].parent;
  return id === ancestor;
}

// Opens a window on a definition ("id") or a whole file ("file") and what has changed in it.
function openSource(kind, value, name) {
  windows.open(`${kind}:${value}`, name,
    () => get(`/api/source?world=${world.id}&${kind}=${encodeURIComponent(value)}`));
}

// --- Panel -------------------------------------------------------------------------------

function element(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

function badge(state, unreadable) {
  const mark = { red: "▲", orange: "●" }[state] ?? "";
  return element("span", `badge ${unreadable ? "unreadable" : state}`, unreadable ? "" : mark);
}

// A clickable line in a list: badge, name, what kind of thing it is, and the reasons.
// `opens` marks an entry that opens a code window: its name is underlined, like a link.
function entry(state, name, kind, reasons, onClick, unreadable, opens) {
  const node = element("div", opens ? "entry opens" : "entry", badge(state, unreadable), element("span", "name", name),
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
  return entry(symbol.state, shortName(id), symbol.term, reasons, () => visit(id), symbol.unreadable);
}

function render() {
  const symbols = Object.entries(world.symbols);
  const count = (test) => symbols.filter(([, s]) => test(s)).length;
  const counts = [
    ["red", "urgent", count((s) => s.state === "red")],
    ["orange", "changed", count((s) => s.state === "orange")],
    ["grey", "unchanged", count((s) => s.state === "grey" && !s.unreadable)],
    ["unreadable", "unreadable", count((s) => s.unreadable)],
  ].filter(([key, , n]) => n || key !== "unreadable");

  panel.replaceChildren(
    element("h1", "", world.repository),
    element("p", "muted", `${world.from} → ${world.to}`),
    element("div", "counts", ...counts.map(([key, label, n]) =>
      element("span", "", badge(key, key === "unreadable"), `${n} ${label}`))),
    ...(status ? [element("p", "muted", status)] : []),
    ...(selected ? details(selected) : overview(symbols)),
  );
}

function overview(symbols) {
  return [
    ...section("Urgent", symbols.filter(([, s]) => s.state === "red")
      .map(([id, s]) => symbolEntry(id, s.reasons))),
    ...section("Removed", [...world.removed]
      .sort((a, b) => (b.state === "red") - (a.state === "red"))
      .map((s) => entry(s.state, s.id.split("/").pop(), s.term, s.reasons,
        () => openSource("id", s.id, s.name), false, true))),
    ...section("Not on the globe", world.files.map((file) => entry(
      file.state,
      file.path,
      file.role,
      [[file.status, file.added === null ? "binary" : `+${file.added} −${file.deleted} lines`]
        .join(" · "), ...file.reasons],
      () => openSource("file", file.path, file.path),
      file.problem,
      true))),
  ];
}

function details(id) {
  const symbol = world.symbols[id];
  const crumbs = [];
  for (let parent = symbol.parent; world.symbols[parent]; parent = world.symbols[parent].parent) {
    const at = parent;
    const link = element("span", "", world.symbols[at].name);
    link.addEventListener("click", () => visit(at));
    crumbs.unshift(link, " ", element("i", "", world.symbols[at].term), " › ");
  }
  const close = element("span", "close", "✕ back");
  close.addEventListener("click", () => select(null, false));
  const own = lines ? relationships(id) : [];
  const relation = (end, edge) => symbolEntry(edge[end],
    [`${edge.kind} · ${edge.confidence} confidence · line ${edge.line}`]);
  const span = symbol.spans[0] ? `:${symbol.spans[0][0]}` : "";
  const where = element("span", "link", `${symbol.file}${span}`);
  where.addEventListener("click", () => openSource("id", id, symbol.name));
  return [
    element("h2", "", "Selected", close),
    element("p", "crumbs", ...crumbs),
    entry(symbol.state, symbol.name, symbol.term, symbol.reasons, () => map.flyTo(symbol),
      symbol.unreadable),
    element("p", "muted", symbol.file ? where : "folder"),
    ...(lines === null ? [] : [
      ...section("Refers to", own.filter((e) => partOf(e.source, id))
        .map((e) => relation("target", e))),
      ...section("Referred to by", own.filter((e) => partOf(e.target, id))
        .map((e) => relation("source", e))),
    ]),
  ];
}
