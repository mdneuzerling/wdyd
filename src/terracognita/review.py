"""What the reader has decided: which code they accept, and which changes they want.

Each decision remembers the code it was about, as a fingerprint. Once that code is different
the decision no longer counts, whoever changed it. Requests gather here until they are
submitted, when they go to the agent as one message.
"""

import textwrap
import uuid

from . import messages, store


def opened(repo):
    return store.opened(repo, "review", {"accepted": {}, "requests": []})


def accept(repo, world, ids):
    codes = {id: world.fingerprint(id) for id in ids}
    with opened(repo) as review:
        review["accepted"] |= {id: {"code": code, "sent": False} for id, code in codes.items()}


def undo(repo, ids):
    """Forget what was accepted, and requests the agent has answered."""
    open_ids = still_open(repo)
    with opened(repo) as review:
        for id in ids:
            review["accepted"].pop(id, None)
        review["requests"] = [r for r in review["requests"] if r["about"] not in ids
                              or r["sent"] is None or r["sent"] in open_ids]


def request(repo, world, about, where, quote, text):
    """Add a change to the log. Nothing is sent yet."""
    code = world.fingerprint(about, inside=True)
    with opened(repo) as review:
        review["requests"].append({"id": uuid.uuid4().hex, "about": about, "where": where,
                                   "quote": quote, "text": text, "code": code, "sent": None})


def remove(repo, id):
    """Take a change out of the log, if it has not been sent."""
    with opened(repo) as review:
        review["requests"] = [r for r in review["requests"] if r["id"] != id or r["sent"]]


def submit(repo, world):
    """Send the agent every change in the log, and what has been accepted."""
    with opened(repo) as review:
        requests = [r for r in review["requests"] if r["sent"] is None]
        accepted = current(review, world)
        if still_open(repo):
            raise ValueError("The agent has not finished with the last review.")
        if not requests and all(a["sent"] for a in accepted.values()):
            raise ValueError("There is nothing to submit.")
        sent = messages.send_review(repo, describe(requests, sorted(accepted)), bool(requests))
        for item in [*requests, *accepted.values()]:
            item["sent"] = sent["id"]


def withdraw(repo, id):
    """Take back a message. What was in a review goes back to the log."""
    with opened(repo) as review:
        if messages.withdraw(repo, id):
            for item in review["requests"]:
                item["sent"] = None if item["sent"] == id else item["sent"]
            for item in review["accepted"].values():
                item["sent"] = False if item["sent"] == id else item["sent"]


def show(repo, world):
    """What the page needs: the log, and the decisions that still count, as {ID: mark}."""
    open_ids = still_open(repo)
    with opened(repo) as review:
        accepted = current(review, world)
        marks = dict.fromkeys(accepted, "accepted")
        for r in review["requests"]:
            if r["code"] == fingerprint(world, r["about"], inside=True):
                marks[r["about"]] = ("requested" if r["sent"] is None else
                                     "sent" if r["sent"] in open_ids else "answered")
        return {"marks": marks, "accepted": sum(not a["sent"] for a in accepted.values()),
                "requests": [r for r in review["requests"] if r["sent"] is None]}


def current(review, world):
    """What was accepted and has not changed since."""
    return {id: a for id, a in review["accepted"].items() if a["code"] == fingerprint(world, id)}


def fingerprint(world, id, inside=False):
    try:
        return world.fingerprint(id, inside)
    except KeyError:
        return None  # no longer there


def still_open(repo):
    return {m["id"] for m in messages.unanswered(messages.everything(repo))}


def describe(requests, accepted):
    """The review, as the agent will read it."""
    parts = ["They requested these changes:"] if requests else ["They requested no changes."]
    for number, r in enumerate(requests, 1):
        parts.append(f"{number}. {r['about']}\n({r['where']})")
        parts += messages.quoted(r)
        parts.append(textwrap.indent(r["text"], "   "))
    if accepted:
        parts.append("They accepted these as they are:\n"
                     + "\n".join(f"- {id}" for id in accepted))
    return "\n\n".join(parts)
