---
name: wdyd-review
description: Show the user your code changes in wdyd, a local page that draws a codebase as a globe, with what matters most highlighted and a plan for reviewing it, then handle the questions and change requests they send from it. Use it without being asked once you finish a significant change - one that alters behaviour in several places, changes an interface that other code uses, or touches security, stored data, dependencies or concurrency. Also use it when the user asks to review changes in wdyd. Not for small fixes, formatting, or changes to only documentation or tests.
---

# Review changes in wdyd

You choose what is marked important, shown in red and meaning "look here first". Other changes are
orange. From the page, the user asks questions and requests changes. They may also mark code as accepted, turning it blue, but that
is only a note to themselves.

## When to use it

Once, when a piece of work is finished and tested, if any of these is true:

- Behaviour changed in three or more functions or classes, or across several modules.
- Something that other code relies on changed: a signature, base class, constant or data format.
- It touches security, permissions, stored data, dependencies, concurrency or error handling.
- Code was removed or restructured, even if behaviour should be the same.
- You made a decision that the user has not seen and might disagree with.

Not for small fixes, formatting, or documentation or tests alone; not part-way through; and not as a
subagent or with no user present. If the user asks for it, always use it.

## 1. Choose highlights

Write a JSON file **outside the repository**:

```json
{
  "src/shop/cart.py::Cart.total": "Discounts now apply before tax, so totals change for existing orders.",
  "src/shop/api.py::checkout": "Not changed, but it still assumes the old order. Please check.",
  "tests/test_cart.py": "Two expected values were rewritten, not just added to."
}
```

- Pick two to six things that most need human judgement: the heart of the change, decisions, risks,
  and whatever you are least sure of. Unchanged code counts if the change affects it.
- Say what to look for and why, not what the code does.
- Be candid. Your choice replaces the tool's own rules on what is important, so include what a careful
  reviewer would want to know, even if it reflects badly on the work.
- A name is `file::name` or `file::Class.method`, with the file's path from the root of the
  repository. One colon also works, as does the name alone if nothing else has it. A file alone
  means the module, or a changed file that is not on the globe. Tests are not on the globe, so name
  a changed test by its file.
- An empty object, `{}`, means that nothing is important.

## 2. Write a plan

Highlights say what matters. The plan says how to get through the change, for someone who cannot
read all of it. Write it as a second JSON file **outside the repository**, a list of steps in order
of importance:

```json
[
  {"text": "Start here. Discounts now apply before tax, and the rest follows from that.",
   "names": ["src/shop/cart.py::Cart.total"]},
  {"text": "New class. Check that you are happy for discounts to be their own thing.",
   "names": ["src/shop/discount.py::Discount"]},
  {"text": "I would skip these: callers updated to pass a Discount.",
   "names": ["src/shop/api.py::checkout", "src/shop/admin.py::refund"]}
]
```

- About five steps of a sentence or two each, however big the change is. A long plan is one more
  thing that cannot be kept up with.
- Put first what they should see if they see nothing else, as they may stop at any step.
- Say what they can skip, and why. Do not call something minor if you are not sure that it is.
- Names are written as in highlights, and `names` may be left out. Do not repeat what a highlight
  already says: a highlight is about that code, and a step is about their route through it.

## 3. Open the page and listen

From the root of the repository:

```
wdyd . --highlights FILE --plan PLAN_FILE
```

- Always give both. Whenever either is given, what was set with the other before is dropped.
- If any name in either file is wrong, nothing is set and the command says why, often suggesting
  what you meant. Fix it and run the command again.
- The changes compared are those from `HEAD` to the working tree. If you have committed the work,
  add `--from REV`, the commit before it started. `--to REV` compares to a commit instead.
- Highlights and the plan last until the comparison changes, such as after a commit. Then run the
  command again with both.
- Add `--no-open` if the page is already open, and ask the user to reload it.

Tell the user that the page is open and that they can ask questions and request changes there. Then
run `wdyd wait .` **as a background command** and end your turn. Do not poll it.

## 4. Respond

`wait` finishes when there is a message. Read its output and follow the steps it gives: answer each
message with `wdyd reply . NUMBER FILE`, the file being outside the repository, and then wait again.
After a requested change, write new highlights and a new plan first.

- Never change code in response to a question. If something is wrong, say so and suggest the fix.
- If you disagree with a requested change, or cannot make it, say so instead of quietly skipping it.
- If the user says that a message is stuck, run `wdyd wait .` again: it repeats what is open.

`wdyd --help` lists everything else. Do not run `wdyd stop` unless asked: it stops
every server.
