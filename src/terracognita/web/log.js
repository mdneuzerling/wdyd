// The change log: what the reader has decided but not yet sent, and the last review sent.
import { element, button } from "./element.js";
import { unanswered } from "./questions.js";

// `nameOf(id)` is a short name for a symbol or file.
export function createLog(agent, node, nameOf) {
  const seenOpen = new Set(); // reviews answered since this page loaded, so the code is newer

  function draw() {
    const { requests, accepted } = agent.review;
    const sent = agent.messages.filter((m) => m.kind === "review").at(-1);
    const open = sent && sent.answer === null;
    if (open) seenOpen.add(sent.id);
    const waiting = requests.length > 0 || accepted > 0;
    node.hidden = !(waiting || sent || agent.problem);
    node.replaceChildren(...[
      ...(sent ? review(sent, open) : []),
      ...(waiting ? [element("h2", "", "Your review")] : []),
      ...requests.map(request),
      accepted ? element("p", "muted", `${accepted} accepted`) : null,
      waiting && !open ? button("Submit", () => agent.press("submit", {}),
        "Send all of this to the agent") : null,
      agent.problem ? element("p", "error", agent.problem) : null,
    ].filter(Boolean));
  }

  function review(sent, open) {
    if (open) return [element("h2", "", "Review sent"), unanswered(agent, sent)];
    const close = element("span", "close", "✕");
    close.addEventListener("click", () => agent.press("withdraw", { id: sent.id }));
    return [
      element("h2", "", "The agent's reply", close),
      element("p", "answer", sent.answer),
      seenOpen.has(sent.id) ? button("Reload", () => location.reload(), "See the new code") : null,
    ];
  }

  function request({ id, about, quote, text }) {
    const remove = element("span", "link", "remove");
    remove.addEventListener("click", () => agent.press("remove", { id }));
    return element("div", "request", element("span", "name", nameOf(about)), " · ", remove,
      quote ? element("pre", "", quote) : null, element("p", "", text));
  }

  agent.watch(node, draw);
  return draw;
}
