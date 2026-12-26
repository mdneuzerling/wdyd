// Windows that can be dragged, stacked, resized and closed. Each shows one definition.

export function createWindows(parent) {
  const open = new Map(); // key -> window
  let front = 10; // above the haze and the panel

  function raise(node) {
    node.style.zIndex = ++front;
  }

  return {
    async open(key, name, load) {
      if (open.has(key)) return raise(open.get(key));
      const title = element("span", "title", name);
      const close = element("button", "", "×");
      close.title = "Close";
      const bar = element("div", "titlebar", title, close);
      const body = element("div", "code", element("p", "", "Loading…"));
      const node = element("section", "window", bar, body);
      const step = (open.size % 8) * 28;
      node.style.left = `${Math.min(330 + step, Math.max(0, innerWidth - 740))}px`;
      node.style.top = `${40 + step}px`;
      open.set(key, node);
      parent.append(node);
      raise(node);
      node.addEventListener("pointerdown", () => raise(node));
      close.addEventListener("click", () => {
        node.remove();
        open.delete(key);
      });
      drag(node, bar);
      try {
        const source = await load();
        title.replaceChildren(`${source.name} `, element("i", "", `${source.term} · ${source.path}`));
        show(body, source);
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
function show(body, { rows, note }) {
  const classes = { "+": "line added", "-": "line removed", gap: "line gap", " ": "line" };
  const lines = rows.map((row) => element("div", classes[row.mark],
    ...(row.mark === "gap" ? [] : [
      element("span", "number", row.old ?? ""),
      element("span", "number", row.new ?? ""),
      element("span", "mark", row.mark),
      element("span", "", ...row.parts.map(([kind, text]) =>
        kind ? element("span", `code-${kind}`, text) : text)),
    ])));
  const empty = rows.length ? null : element("p", "", "There is no code to show.");
  body.replaceChildren(...[note && element("p", "", note), empty,
    element("div", "lines", ...lines)].filter(Boolean));
  const first = body.querySelector(".added, .removed");
  if (first) body.scrollTop = Math.max(0, first.offsetTop - 60);
}

// Text is only ever added as text, so code cannot become part of the page.
function element(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}
