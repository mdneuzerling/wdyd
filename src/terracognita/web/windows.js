// Windows that can be dragged, stacked, resized and closed.
import { element } from "./element.js";

// `follow(id, name)` is called when a linked name in the code is clicked. `foot(about, source, body)`
// makes what goes below the code.
export function createWindows(parent, follow, foot) {
  let opened = 0;
  let front = 10; // above the haze and the panel

  function raise(node) {
    node.style.zIndex = ++front;
  }

  // An empty window. `onClose` is called once it has been closed.
  function create(name, className, body, left, top, onClose) {
    const title = element("span", "title", name);
    const close = element("button", "", "×");
    close.title = "Close";
    const bar = element("div", "titlebar", title, close);
    const node = element("section", `window ${className}`, bar, body);
    node.style.left = `${left}px`;
    node.style.top = `${top}px`;
    parent.append(node);
    raise(node);
    node.addEventListener("pointerdown", () => raise(node));
    close.addEventListener("click", () => {
      node.remove();
      onClose?.();
    });
    drag(node, bar);
    return { node, title };
  }

  return {
    create,
    // A window on one definition or file.
    async open(name, load, about) {
      const body = element("div", "code", element("p", "", "Loading…"));
      const step = (opened++ % 8) * 28; // so that one does not hide another
      const { node, title } = create(name, "source", body,
        Math.min(330 + step, Math.max(0, innerWidth - 740)), 40 + step);
      try {
        const source = await load();
        title.replaceChildren(`${source.name} `, element("i", "", `${source.term} · ${source.path}`));
        show(body, source, follow);
        node.append(foot(about, source, body));
      } catch (error) {
        body.replaceChildren(element("p", "", error.message));
      }
    },
  };
}

function drag(node, bar) {
  bar.addEventListener("pointerdown", (down) => {
    if (down.button !== 0 || down.target.closest("button")) return;
    const [x, y] = [down.clientX - node.offsetLeft, down.clientY - node.offsetTop];
    down.preventDefault(); // or the drag would also select the page underneath
    bar.setPointerCapture(down.pointerId);
    const move = (event) => {
      // Some of the title bar always stays on screen, so that it can be dragged back.
      node.style.left = `${Math.min(innerWidth - 60, Math.max(60 - node.offsetWidth, event.clientX - x))}px`;
      node.style.top = `${Math.min(innerHeight - 30, Math.max(0, event.clientY - y))}px`;
    };
    bar.addEventListener("pointermove", move);
    bar.addEventListener("lostpointercapture", () => bar.removeEventListener("pointermove", move),
      { once: true });
  });
}

// The diff, laid out as Git would: old number, new number, mark, text.
function show(body, { rows, note }, follow) {
  const classes = { "+": "line added", "-": "line removed", gap: "line gap", " ": "line" };
  const lines = rows.map((row) => element("div", classes[row.mark],
    ...(row.mark === "gap" ? [] : [
      element("span", "number", row.old ?? ""),
      element("span", "number", row.new ?? ""),
      element("span", "mark", row.mark),
      element("span", "", ...row.parts.map((part) => piece(part, follow))),
    ])));
  const empty = rows.length ? null : element("p", "", "There is no code to show.");
  body.replaceChildren(...[note && element("p", "", note), empty,
    element("div", "lines", ...lines)].filter(Boolean));
  const first = body.querySelector(".added, .removed");
  if (first) body.scrollTop = Math.max(0, first.offsetTop - 60);
}

// A piece of a line. One with a target is underlined, and opens that definition.
function piece([kind, text, target], follow) {
  if (!target) return kind ? element("span", `code-${kind}`, text) : text;
  const node = element("span", kind ? `goto code-${kind}` : "goto", text);
  node.addEventListener("click", () => {
    if (getSelection().isCollapsed) follow(target, text); // not at the end of selecting text
  });
  return node;
}
