// The foot of a code window: ask about the code, ask for a change, or accept it.
import { element, button } from "./element.js";

// A box to write in, with a button for each way of sending it. Enter uses the first.
// `ways` is [[label, action]], and `extra()` gives what else to send.
export function createBox(agent, placeholder, ways, extra, onSent) {
  const box = element("textarea");
  box.rows = 1;
  box.placeholder = placeholder;
  const problem = element("p", "error");
  const send = async (action) => {
    if (!box.value.trim() || box.disabled) return;
    box.disabled = true;
    problem.textContent = "";
    try {
      await agent.send(action, { ...extra(), text: box.value });
      box.value = "";
      onSent();
    } catch (error) {
      problem.textContent = `Not sent: ${error.message}`; // and still in the box
    }
    box.disabled = false;
    box.focus();
  };
  box.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      send(ways[0][1]);
    }
  });
  return [box, ...ways.map(([label, action]) => button(label, () => send(action))), problem];
}

// Accept, or undo that. `changes` is [[ID, symbol or file]]: what has changed here or inside.
export function verdict(agent, about, changes) {
  const left = changes.filter(([, item]) => item.state !== "blue");
  const important = left.filter(([, item]) => item.state === "red").length;
  const { marks } = agent.review;
  if (left.length) {
    const alone = left.length === 1 && left[0][0] === about;
    const label = alone ? "Accept"
      : `Accept ${left.length === 1 ? "1 change" : `all ${left.length} changes`} inside`
        + (important ? `, ${important} important` : "");
    return button(label, () => agent.press("accept", { ids: left.map(([id]) => id) }));
  }
  if (marks[about] === "answered" || changes.some(([id]) => marks[id] === "accepted")) {
    return button("Undo", () => agent.press("undo", { ids: [about, ...changes.map(([id]) => id)] }));
  }
  return null;
}

// `about` is the ID or file the window shows, and `where` says more for the agent. `code` is
// the part of the window that holds `rows`, which can be selected.
export function createFoot(agent, about, where, code, rows, changes) {
  const thread = element("div", "thread");
  const quoted = element("div", "quoted");
  const decision = element("span", "");
  let quote = "";

  function setQuote(text) {
    quote = text;
    quoted.replaceChildren(...(text
      ? [element("pre", "", text), button("×", () => setQuote(""), "Do not quote this")] : []));
  }
  // Kept, as the page has one selection and typing in the box ends it.
  code.addEventListener("pointerdown", () => {
    document.addEventListener("pointerup", () => setTimeout(() => {
      const text = selectedLines(code, rows);
      if (text) setQuote(text);
    }), { once: true });
  });

  const box = createBox(agent, "Ask about this code, or say what to change",
    [["Ask", "ask"], ["Request change", "request"]], () => ({ about, where, quote }), () => {
      setQuote("");
      thread.scrollTop = thread.scrollHeight;
    });
  const foot = element("div", "writing foot", thread, quoted, ...box, decision);

  let drawn = null;
  const draw = () => {
    decision.replaceChildren(...[verdict(agent, about, changes())].filter(Boolean));
    const own = agent.messages.filter((m) => m.about === about);
    const now = JSON.stringify([own, agent.listening]);
    if (now === drawn) return; // so that text being selected stays selected
    drawn = now;
    thread.replaceChildren(...own.flatMap((m) => [
      m.quote && element("pre", "", m.quote),
      element("p", "question", m.text),
      m.answer === null ? unanswered(agent, m) : element("p", "answer", m.answer),
    ].filter(Boolean)));
  };
  agent.watch(foot, draw);
  draw();
  return foot;
}

// Where a message has got to, and a way to take it back.
export function unanswered(agent, message) {
  const withdraw = element("span", "link", "withdraw");
  withdraw.addEventListener("click", () => agent.press("withdraw", { id: message.id }));
  const status = message.delivered ? "Sent, no answer yet"
    : agent.listening ? "Sending"
      : `No agent is listening. Ask yours to run: ${agent.wait}`;
  return element("p", "muted", `${status} · `, withdraw);
}

// The lines that the selection touches, as a diff with line numbers.
function selectedLines(code, rows) {
  const selection = getSelection();
  if (selection.isCollapsed || !selection.rangeCount) return "";
  const range = selection.getRangeAt(0);
  return [...code.querySelectorAll(".line")].flatMap((line, index) => {
    if (!range.intersectsNode(line)) return [];
    const part = document.createRange(); // what is selected of this line, which may be nothing
    part.selectNodeContents(line);
    if (range.compareBoundaryPoints(Range.START_TO_START, part) > 0) {
      part.setStart(range.startContainer, range.startOffset);
    }
    if (range.compareBoundaryPoints(Range.END_TO_END, part) < 0) {
      part.setEnd(range.endContainer, range.endOffset);
    }
    if (!part.toString()) return [];
    const row = rows[index];
    return `${String(row.new ?? row.old).padStart(4)} ${row.mark} ${row.text}`;
  }).join("\n");
}
