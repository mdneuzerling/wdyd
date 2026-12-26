// Loads the world, and draws the panel beside the globe.
import { createMap } from "./map.js";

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
let selected = null;
let changedLines = [];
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
    changedLines = traced.lines;
    status = "";
  } catch (error) {
    status = `References could not be traced: ${error.message}`;
  }
  map.draw(world, selected);
  if (selected) await select(selected, false);
  else {
    map.showLines(changedLines);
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

let relationships = null;

// Continents and regions are frames for other places. They can be selected only when
// code of their own, such as an import, has something to report.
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

async function select(id, fly) {
  selected = id;
  remember(id);
  relationships = null;
  map.draw(world, selected);
  map.showLines(selected ? [] : changedLines);
  render();
  if (!id) return;
  if (fly) map.flyTo(world.symbols[id]);
  try {
    const { lines } = await get(`/api/references?world=${world.id}&focus=${encodeURIComponent(id)}`);
    if (selected !== id) return;
    // Lines that stay inside the selection would only be a tangle.
    relationships = lines.filter((e) => partOf(e.source, id) !== partOf(e.target, id));
    const ends = {};
    for (const edge of relationships) {
      for (const end of [edge.source, edge.target]) ends[end] = world.symbols[end];
    }
    map.showLines(relationships, true, ends);
  } catch (error) {
    status = error.message;
  }
  render();
}

function inside(id, ancestor) {
  while (world.symbols[id] && id !== ancestor) id = world.symbols[id].parent;
  return id === ancestor;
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

// A clickable line in a list: badge, name, and the reasons underneath.
function entry(state, name, reasons, onClick, unreadable) {
  const node = element("div", "entry", badge(state, unreadable), element("span", "name", name),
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
  return entry(symbol.state, shortName(id), reasons, () => visit(id), symbol.unreadable);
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
      .map((s) => entry(s.state, s.id.split("/").pop(), s.reasons, null))),
    ...section("Not on the globe", world.files.map((file) => entry(
      file.state,
      file.path,
      [[file.role, file.status, file.added === null ? "binary" : `+${file.added} −${file.deleted} lines`]
        .join(" · "), ...file.reasons],
      null,
      file.problem))),
  ];
}

function details(id) {
  const symbol = world.symbols[id];
  const crumbs = [];
  for (let parent = symbol.parent; world.symbols[parent]; parent = world.symbols[parent].parent) {
    const at = parent;
    const link = element("span", "", world.symbols[at].name);
    link.addEventListener("click", () => visit(at));
    crumbs.unshift(link, " › ");
  }
  const close = element("span", "close", "✕ back");
  close.addEventListener("click", () => select(null, false));
  const lines = relationships ?? [];
  const relation = (end, edge) => symbolEntry(edge[end],
    [`${edge.kind} · ${edge.confidence} confidence · line ${edge.line}`]);
  const span = symbol.spans[0] ? `:${symbol.spans[0][0]}` : "";
  return [
    element("h2", "", symbol.term, close),
    element("p", "crumbs", ...crumbs),
    entry(symbol.state, symbol.name, symbol.reasons, () => map.flyTo(symbol), symbol.unreadable),
    element("p", "muted", symbol.file ? `${symbol.file}${span}` : "folder"),
    ...(relationships === null ? [element("p", "muted", "Tracing relationships…")] : [
      ...section("Refers to", lines.filter((e) => partOf(e.source, id))
        .map((e) => relation("target", e))),
      ...section("Referred to by", lines.filter((e) => partOf(e.target, id))
        .map((e) => relation("source", e))),
    ]),
  ];
}
