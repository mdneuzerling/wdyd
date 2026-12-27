"""Messages between the page and a coding agent.

An agent cannot be interrupted, but it can wait. It runs `terracognita wait` in the
background, which sits idle until there is a message, prints it and exits. The agent's
harness sees the command finish and wakes the agent, which sends its answer with
`terracognita reply`.

Messages are kept in a file beside the server's record. Each stays open until it is
answered, and waiting again repeats whatever is open, so a missed wake-up loses nothing.
Nothing here is particular to one harness.
"""

import textwrap
import time
import uuid

from filelock import FileLock, Timeout

from . import daemon, store

FINISHES = "It finishes when there is a message. Read its output then."
POLL = 0.5  # seconds between looks for a message
GONE = 60  # seconds without a server before giving up. A restart takes 30 at most.


def opened(repo):
    return store.opened(repo, "messages", [])


def everything(repo):
    with opened(repo) as messages:
        return messages


def ask(repo, about, where, quote, text):
    """Add a question about a symbol or file.

    `where` describes it to the agent, and `quote` is the lines selected, if any.
    """
    return send(repo, kind="question", about=about, where=where, quote=quote, text=text)


def send_review(repo, text, changes):
    """Add a review. `changes` is whether it asks for any."""
    return send(repo, kind="review", text=text, changes=changes)


def send(repo, **message):
    with opened(repo) as messages:
        message |= {"id": len(messages) + 1, "delivered": False, "answer": None, "withdrawn": False}
        messages.append(message)
        return message


def answer(repo, id, text):
    """Answer a message. Returns the IDs still open, or None if this one is not."""
    with opened(repo) as messages:
        message = next((m for m in unanswered(messages) if m["id"] == id), None)
        if not message:
            return None
        message["answer"] = text
        return [m["id"] for m in unanswered(messages)]


def withdraw(repo, id):
    """Hide a message. Returns whether it was still open.

    It keeps its ID, so that a late answer cannot go to another.
    """
    with opened(repo) as messages:
        was_open = any(message["id"] == id for message in unanswered(messages))
        for message in messages:
            message["withdrawn"] |= message["id"] == id
        return was_open


def unanswered(messages):
    return [m for m in messages if m["answer"] is None and not m["withdrawn"]]


def listening(repo):
    """Whether an agent is waiting. The operating system drops the lock if it is killed."""
    return daemon.is_held(store.path(repo, "waiting"))


def wait(repo):
    """Wait for messages, and return what to tell the agent."""
    daemon.STATE.mkdir(parents=True, exist_ok=True)
    turn, mine = store.path(repo, "turn"), uuid.uuid4().hex
    turn.write_text(mine)  # whoever was waiting sees this, and lets go of the lock
    try:
        with FileLock(store.path(repo, "waiting"), timeout=daemon.WAIT):
            seen = time.monotonic()
            while turn.read_text() == mine:
                if found := deliver(repo):
                    return found
                if daemon.is_locked(daemon.record_path(repo)):
                    seen = time.monotonic()
                elif time.monotonic() - seen > GONE:
                    return "Terra Cognita was stopped, so there is nothing to wait for."
                time.sleep(POLL)
    except Timeout:
        pass
    return "Another `terracognita wait` has taken over. Do not wait again in this session."


def deliver(repo):
    """What to tell the agent about the open messages, or None if there are none."""
    with opened(repo) as messages:
        waiting = unanswered(messages)
        for message in waiting:
            message["delivered"] = True
        return describe(repo, waiting) if waiting else None


def describe(repo, waiting):
    """Everything the agent needs to know, as it may have forgotten how this works."""
    parts = ["A message from the person reviewing this code in Terra Cognita."]
    for message in waiting:
        if is_review(message):
            parts += [f"--- Review {message['id']}", message["text"]]
        else:
            parts.append(f"--- Question {message['id']}, about {message['about']}\n"
                         f"({message['where']})")
            parts += [*quoted(message), message["text"]]
    parts.append("--- What to do")
    if not all(map(is_review, waiting)):
        parts.append("For each question: work out the answer. Do not change any code for it: they "
                     "asked a question, not for a change.")
    if any(message.get("changes") for message in waiting):
        parts.append(f"""For a review with changes:
- Make the changes, and check them as you usually would. If you disagree with one or cannot make
  it, leave it and say so in your reply.
- Leave what they accepted alone, unless a change needs it. If so, say so in your reply.
- Write new highlights to a JSON file outside the repository, for what they should look at now, and
  run: {highlight(repo)}""")
    if any(map(is_review, waiting)):
        parts.append("Accepting code is not permission to commit or push it.")
    parts.append(f"""Then reply to each message, by its number. Write the reply, as short plain text, to a file outside
the repository, and run: terracognita reply "{repo}" NUMBER FILE
For a review, say what you did about each change.

{again(repo)}""")
    return "\n\n".join(parts)


def is_review(message):
    return message.get("kind") == "review"


def quoted(item):
    if not item["quote"]:
        return []
    return ["They selected these lines, where + is new and - was removed:\n"
            + textwrap.indent(item["quote"], "    ")]


def highlight(repo):
    """The command that sets highlights without changing what is being compared."""
    record = daemon.read(daemon.record_path(repo)) or {}
    revisions = "".join(f" --{end}={record[end]}" for end in ("from", "to") if record.get(end))
    return f'terracognita "{repo}"{revisions} --no-open --highlights FILE'


def again(repo):
    return f"Then run this in the background and end your turn: {command(repo)}\n{FINISHES}"


def invite(repo):
    return ("The reader can ask a coding agent about the code, or for changes. If you are one, run this in the "
            f"background and end your turn: {command(repo)}\n{FINISHES}")


def command(repo):
    return f'terracognita wait "{repo}"'
