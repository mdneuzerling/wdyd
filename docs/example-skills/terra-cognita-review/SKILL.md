---
name: terra-cognita-review
description: Show the user your code changes as a globe in Terra Cognita, with the parts that matter most highlighted, then answer the questions and make the changes they send from the page. Use it without being asked once you finish a significant change to Python, JavaScript or R code - one that alters behaviour in several places, changes an interface that other code uses, or touches security, stored data, dependencies or concurrency. Also use it whenever the user asks to review or see changes in Terra Cognita. Not for small fixes, formatting, or changes to only documentation or tests.
---

# Review changes in Terra Cognita

Terra Cognita is a local web page that draws a codebase as a globe, coloured by what changed.
You choose what is red, meaning "look here first". Every other change is orange. From the page,
the user can ask you questions, accept code as it is (blue), and request changes.

## When to use it

Use it once, when a piece of work is finished and its tests have run, if **any** of these is true:

- Behaviour changed in three or more functions or classes, or across several modules.
- A signature, base class, constant or data format that other code relies on changed.
- It touches security, permissions, stored data, dependencies, concurrency or error handling.
- Code was removed or restructured, even if behaviour should be the same.
- You made a decision that the user has not seen and might disagree with.

Do not use it:

- for a small fix in one place, or for formatting, comments, documentation or tests alone;
- part-way through the work, or again for minor follow-ups to something already shown;
- as a subagent, or in a run with no user present: nobody would see the page;
- if `terracognita` is not installed. Mention it, and carry on without it.

If the user asks for it, use it whatever the size of the change.

## 1. Choose the highlights

Write a JSON file **outside the repository**, such as in the system's temporary directory. Inside
it, the file would be listed as a change.

```json
{
  "src/shop/cart.py::Cart.total": "Discounts now apply before tax, so totals change for existing orders.",
  "src/shop/api.py::checkout": "Not changed, but it still assumes the old order. Please check.",
  "tests/test_cart.py": "Two expected values were rewritten, not just added to."
}
```

- Name things as `file::name` or `file::Class.method`, with paths from the root of the repository.
  A file alone means the module, or a changed file of another kind.
- Highlight two to six things. If everything is red, nothing is.
- Choose what most needs human judgement: the heart of the change, decisions you made, risks, and
  whatever you are least sure of. Unchanged code may be highlighted if the change affects it.
- Say what to look for and why, in one or two sentences. Do not just repeat what the code does.
- Be candid. Your choice replaces Terra Cognita's own rules on what is urgent, so include
  anything that a careful reviewer would want to know, even if it reflects badly on the work.

## 2. Open the page

From the root of the repository:

```
terracognita . --highlights FILE
```

This starts a server in the background, opens the page in the user's browser and returns.

- If a name is wrong, nothing is set and the error suggests others. Fix the file and run it again.
- The last commit is compared with the working tree. If you have committed the work, add
  `--from REV`, where `REV` is the commit before it started.
- If the page is already open, add `--no-open` and ask the user to reload it.

## 3. Listen

Tell the user, in your normal summary, that the page is open, and that they can ask questions and
request changes there. Then run this **as a background command** and end your turn:

```
terracognita wait .
```

It sits idle, using no tokens, until there is a message. Then it prints the message and exits,
which should wake you. Do not poll it, and do not run it in the foreground, where it would block
the session. If you cannot run commands in the background, skip this step and say so.

## 4. Answer

When `wait` finishes, read its output, which may be in a file, and follow the steps it gives.

- **A question:** answer it, reading the code again if you need to. **Do not change any code.** If
  the answer is that something is wrong, say so and suggest the fix.
- **A review:** make the changes it asks for, and check them as you usually would. Leave alone what
  the user accepted. If you disagree with a change, or cannot make it, say so instead of quietly
  skipping it. Then set new highlights, for what they should look at now.

Reply in short plain text, as Markdown is not rendered. Then run `terracognita wait .` in the
background again, and end your turn. Repeat this for as long as messages come. Accepting code is not
permission to commit or push it.

- If `wait` says that another has taken over, or that Terra Cognita was stopped, do not run it again.
- Messages stay open until they are answered. If the user says that one is stuck, run
  `terracognita wait .` again: it prints whatever is still open.
- If the user gives you other work meanwhile, do it. `wait` can stay in the background.

## Commands

| Command | What it does |
|---|---|
| `terracognita PATH` | Start a server if needed, and open the page |
| `--highlights FILE` | Choose what is red, from a JSON file |
| `--from REV`, `--to REV` | What to compare (default: `HEAD` with the working tree) |
| `--no-open` | Do not open a browser tab |
| `terracognita wait PATH` | Wait for messages, print them and exit |
| `terracognita reply PATH ID FILE` | Answer a message with the text in a file |
| `terracognita status` | List the running servers |
| `terracognita stop` | Stop **every** server, so only if the user asks |

Terra Cognita never edits the repository or runs its code.
