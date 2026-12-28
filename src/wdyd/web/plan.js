// The plan: the agent's steps for going about the change, in a window at the top right. When
// closed, a button there brings it back.
import { element, button } from "./element.js";

const WIDTH = 300;

// `refer(target)` shows a symbol or file with its links, or null if there is no such thing.
export function createPlan(windows, parent, world, refer) {
  if (!world.plan?.length) return;
  // Kept by the browser tab, so that a reload does not reopen a plan that was closed.
  const memory = `closed plan in ${world.repository}`;
  const written = JSON.stringify(world.plan);
  const reopen = button("Plan", () => open());
  reopen.id = "reopen";

  function open() {
    sessionStorage.removeItem(memory);
    reopen.remove();
    const steps = world.plan.map(({ text, targets }) => element("li", "",
      element("p", "", text), ...targets.map(refer).filter(Boolean)));
    windows.create("Plan", "plan", element("div", "steps", element("ol", "", ...steps)),
      Math.max(0, innerWidth - WIDTH - 12), 12, () => {
        sessionStorage.setItem(memory, written);
        parent.append(reopen);
      });
  }

  if (sessionStorage.getItem(memory) === written) parent.append(reopen);
  else open();
}
