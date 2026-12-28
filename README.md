# Terra Cognita

See a codebase, and changes to it, as a globe. It is for understanding code and judging
changes to it, especially changes made by coding agents. It only displays: it never edits
the repository or runs its code, and it works offline.

![A changed function selected on the globe, with what it refers to listed on the left and its diff open in a window with buttons to ask, request a change or accept](docs/images/screenshot1.webp)

It reads Python, JavaScript (`.js`, `.mjs`, `.cjs`) and, as an optional extra, R (`.R`), each as
its own set of continents.
Other files that change are listed beside the globe.

## Install

Needs Python 3.11 or later and Git. It is developed on macOS; Windows has not been tested yet. From a clone of this repository:

```
pip3 install -e .
```

For R support, use this instead. It builds a parser from GitHub, so it needs a C compiler, but not
R itself:

```
pip3 install -e '.[r]'
```

## Use

```
terracognita .         # ensure a server is running, open a tab, exit
terracognita serve .   # run the server in the foreground, for debugging
terracognita status    # list the running servers
terracognita stop      # stop all running servers

terracognita wait .           # for coding agents: wait for messages, then print them
terracognita reply . 3 FILE   # for coding agents: answer message 3 with the text in a file
```

`.` is the directory to look at; any path will do. If a directory is itself called
`serve`, `status`, `stop`, `wait` or `reply`, write it as `./serve`.

Each directory has its own background server, listening on 127.0.0.1 only. Reload the
page to see the latest changes to the code. Stop the servers after upgrading Terra Cognita,
so that the next one runs the new version.

### Options

By default, the last commit (`HEAD`) is compared with the working tree.

| Option       | Applies to             | Meaning                              |
|--------------|------------------------|--------------------------------------|
| `--from REV` | `terracognita`, `serve` | Compare from this Git revision       |
| `--to REV`   | `terracognita`, `serve` | Compare to this Git revision         |
| `--port N`   | `terracognita`, `serve` | Port to listen on (default: any free) |
| `--no-open`  | `terracognita`          | Do not open a browser tab            |
| `--highlights FILE` | `terracognita`   | Choose what is urgent (see below)    |
| `--plan FILE` | `terracognita`         | Say how to go about it (see below)   |

For example, `terracognita . --from main` shows what differs from `main`, and
`terracognita . --from HEAD~3 --to HEAD` shows the last three commits.

Running `terracognita` again with different options restarts that directory's server.

`serve` does not open a tab: visit the address it prints, and press Ctrl-C to stop it. It
will not start while another server is running for the same directory.

Background servers keep their records and logs in `~/.local/state/terracognita/`
(or under `$XDG_STATE_HOME`).

### Highlights

Terra Cognita has its own rules for what is urgent, shown in red. A coding agent can say
what deserves attention instead, in a JSON file of names and descriptions:

```json
{
  "src/shop/cart.py::Cart.total": "The main change: discounts now apply before tax.",
  "tests/test_cart.py": "Two tests were rewritten, not just extended."
}
```

```
terracognita . --highlights /tmp/highlights.json
```

- What is named turns red, changed or not. Every other change is orange, and what the rules
  noticed is still written in its details.
- A name is `file::name` or `file::Class.method`. One colon also works, and so does the name
  alone if nothing else has it. A file alone means the module, or a changed file that is not
  on the globe. If any name is wrong, nothing is set and the command says why.
- Keep the file outside the repository, or it will be listed as a change itself.
- Highlights last until `--highlights` or `--plan` is next given, or until something else is compared, such as after
  a commit. An empty file, `{}`, means that nothing is urgent.
- If the page is already open, reload it.

### Plan

A coding agent can also say how to go about a change, as a JSON list of steps. It appears in a
window at the top right, and a "Plan" button brings it back once closed.

```json
[
  {"text": "Start here. The rest follows from this.", "names": ["src/shop/cart.py::Cart.total"]},
  {"text": "I would skip these: callers updated to match.", "names": ["src/shop/api.py::checkout"]}
]
```

```
terracognita . --plan /tmp/plan.json
```

Names work as they do for highlights, and may be left out. Clicking one goes to it. A plan changes
no colours, and lasts as long as highlights do. An empty list, `[]`, removes it.

Give both together: whenever either option is used, what was set with the other before is dropped.

### Questions

Ask your agent about the code from the bottom of any code window. Enter sends the question,
and any lines you select are quoted. The answer appears in the same window.

The agent has to be listening. `--highlights` tells it how; otherwise ask it to run
`terracognita wait .` in the background. Questions asked before then are kept until it does.
Answers are cleared once you commit.
What you ask, and the lines you quote, go to your agent and so to whoever runs its model.

### Reviewing

Accept code as it is, or request a change, from the side bar or a code window. Either turns it
blue. Accepting a module or class accepts every change inside it. It is only a note to yourself
that you are done with something: the changes are already in, and your agent is not told.

Requests gather in a log at the bottom right, and nothing is sent until you press Submit. Your
agent then gets all of them at once. When it replies, reload
the page to see the new code.

Blue lasts only while the code stays as it was when you decided, whoever changes it. If the
agent leaves something as it was, it stays blue with an Undo button, and the reply should say why.

### Calling it automatically

[`terra-cognita-review`](docs/example-skills/terra-cognita-review/SKILL.md) is an example skill
that teaches an agent all of this, and to open Terra Cognita after any significant change. Copy
its folder to where your agent looks for skills: `~/.claude/skills/` for Claude Code, or
`~/.copilot/skills/` for GitHub Copilot CLI.

It is meant to be changed. What counts as significant is set in two places: the `description` at
the top, which is what the agent reads to decide whether to use the skill, and "When to use it".

### Which agents

This works with any agent that can write a file and run a command, and for questions and reviews, one that
is woken when a background command finishes. It has been tested only with Claude Code, on
macOS. GitHub Copilot CLI should work too.

## Icons

The logos are used in their own colours: Python (a trademark of the
[Python Software Foundation](https://www.python.org/community/logos/)),
JavaScript ([Christopher Williams](https://github.com/voodootikigod/logo.js), MIT),
CSS ([CSS-Next](https://github.com/CSS-Next/logo.css), CC0),
Markdown ([Dustin Curtis](https://github.com/dcurtis/markdown-mark), CC0) and
R ([The R Foundation](https://www.r-project.org/logo/), CC BY-SA 4.0).
The JSON and image icons are our own drawings.
