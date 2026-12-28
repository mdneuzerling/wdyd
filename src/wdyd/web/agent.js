// What passes between the reader and a coding agent, kept up to date with the server.

const LOOK = 1000; // milliseconds between looks
const MISSES = 2; // looks in a row that find no server before the page says so

export function createAgent() {
  const watchers = new Map(); // part of the page -> how to draw it
  let latest = 0; // so that a slow reply cannot undo a newer one
  let looks = 0;
  let missed = 0;

  const agent = {
    world: 0, // the ID of the world on the page
    compared: [], // what it compares, as labels
    listening: false,
    wait: "", // the command that makes an agent listen
    messages: [],
    review: { marks: {}, requests: [] },
    reachable: true, // whether the server is there
    problem: "", // why the last thing done from a button failed

    // Calls `draw` whenever something changes, for as long as `node` is on the page.
    watch(node, draw) {
      watchers.set(node, draw);
    },
    // Tells the server something. Throws if it refuses.
    async send(action, data) {
      await call(`/api/${action}`, { world: agent.world, compared: agent.compared, ...data });
      await refresh();
    },
    // The same, for a button with nowhere of its own to say what went wrong.
    async press(action, data) {
      agent.problem = "";
      await agent.send(action, data).catch((error) => (agent.problem = error.message));
      redraw();
    },
    refresh,
  };

  async function refresh() {
    const look = ++looks;
    let found;
    try {
      found = await call(`/api/messages?world=${agent.world}`);
    } catch (error) {
      if (error instanceof Unreachable && ++missed === MISSES) {
        agent.reachable = false;
        redraw();
      }
      return; // what is shown stays as it is
    }
    missed = 0;
    if (!agent.reachable) {
      agent.reachable = true;
      redraw();
    }
    if (look < latest) return;
    latest = look;
    // Answers about another comparison are left for when it is back.
    found.messages = found.messages.filter((m) => m.answer === null
      || JSON.stringify(m.compared) === JSON.stringify(agent.compared));
    found.review ??= agent.review; // the page is out of date, until it is reloaded
    const kept = Object.fromEntries(Object.keys(found).map((key) => [key, agent[key]]));
    if (JSON.stringify(found) === JSON.stringify(kept)) return;
    Object.assign(agent, found);
    redraw();
  }

  function redraw() {
    for (const [node, draw] of watchers) node.isConnected ? draw() : watchers.delete(node);
  }

  setInterval(() => document.hidden || refresh(), LOOK);
  return agent;
}

class Unreachable extends Error {}

async function call(url, sent) {
  const response = await fetch(url, sent && {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(sent),
  }).catch(() => {
    throw new Unreachable("the server is not reachable.");
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}
