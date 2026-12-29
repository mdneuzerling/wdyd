# wdyd - What Did You Do?

Nobody knows where AI-assisted programming will end up. I'm in the camp of "I want to retain _some_ control over and comprehension of the code for which I am responsible". I don't like the feeling of a code base slipping away from me, but I also know that I'm not going to read every single line. I want that sweet spot between vibe coding and hand writing code.

I did not find typical coding harnesses suitable for this. They gave me a list of files that were changed, and that was it. The agent should be helping me review and comprehend. It should give me some hints as to what is most important, and what I can probably skip. I designed `wdyd` to fit into my Claude Code/GitHub Copilot workflow to help me comprehend the changes that the agent was making, and to let me push back if I wanted to.

`wdyd` is a Python package with a CLI that runs an app in your browser. This app:

* visualises the codebase as a geography on a globe
* allows me to focus on a particular object, and see its dependencies and reverse dependencies, or view its code
* highlights which objects the agent thinks I should focus on, and tells me why it thinks those are important
* provides a plan for what I should review and why
* allows me to ask questions about a particular change from within the app
* allows me to request changes from within the app.

You can run the application (without LLM support) directly via CLI if you just want to visualise your code base and see the changes. It has some heuristics for what to tag as important. For proper usage, I recommend adding a skill to your harness that calls the application. An example skill is provided in `docs/example-skills/`. Your agent will provide the necessary highlights and review plan, and all LLM calls (questions and changes) flow back through the existing harness (Claude Code/GitHub Copilot). This application itself does not make any direct API calls to an LLM.

---

![A changed function selected on the globe, with what it refers to listed on the left and its diff open in a window with buttons to ask, request a change or accept](docs/images/screenshot1.webp)
_A changed function selected on the globe, with what it refers to listed on the left and its diff open in a window with buttons to ask, request a change or accept_

![Ask questions about a change directly from the app, or propose changes. These actions are routed through the coding harness.](docs/images/question-example.webp)
_Ask questions about a change directly from the app, or propose changes. These actions are routed through the coding harness._

![The full globe, showing modules as continents and dependencies as lines.](docs/images/screenshot2.webp)
_The full globe, showing modules as continents and dependencies as lines._

![Focusing on a single object, which the agent has marked as important by colouring it red. All non-important changes are marked in yellow.](docs/images/screenshot3.webp)
_Focusing on a single object, which the agent has marked as important by colouring it red. All non-important changes are marked in yellow._

---

It reads Python, JavaScript (`.js`, `.mjs`, `.cjs`) and, as an optional extra, R (`.R`). Other files (including test files) that change are listed beside the globe. It can't currently capture relationships between objects of different languages.

The goal here is _not_ governance. If you or I choose to accept all changes made by the agent without looking at them, we have that right, and this tool won't try to stop us.

We're in the era of personalised software, and this app is written with my workflow in mind. However, if you find this useful or you would like to see changes, please let me know. I can't say that this is definitely the best way to retain some control over your codebase, but I do believe there's a better way than what existing harnesses provide.

### FAQ

_Q. Why not just ask the agent to help you review the code?_\
A. You can! And if that works for you, then this tool is superfluous. Personally, I don't like that the harness provides a linear stream of text. I don't know what shape a codebase is, but it's typically not linear.

_Q. Could you not just use an IDE to review the changes?_\
A. You can! And if that works for you, then this tool is superfluous. I wanted to see which objects (functions and variables) changed and how they connect, rather than reviewing file by file.

_Q. Is this vibe-coded?_\
A. Yes.

_Q. What platforms/harnesses does this work on?_\
A. I've tested this on Mac with Claude Code, although in theory it should work with Windows, and also with GitHub Copilot CLI.

_Q. Can it support more languages?_\
A. Yes. Any language with tree-sitter support could be considered. Each language provided as a plugin for the project.

_Q. What should I review and what should I skip?_\
A. Ultimately, this is up to you and your project. I tend to review API code line-by-line, whereas I'm a little more reckless on front-ends and internal tooling.

_Q. How does the coding harness interact with the app?_\
A. The app can't directly interact with the harness. Instead, the harness runs `wdyd wait` in the background. When you ask a question or submit changes, the app writes a message to a temporary file. `wait` sees the message, prints it with instructions, and exits. The harness sees that the background command has finished, processes the inputs, and replies by passing a text file to `wdyd reply`. Then the `wait` loop repeats.

_Q. What does accepting changes do?_\
A. Nothing, really. The agent doesn't consider it. Accepting a change turns the object blue, and removes it from the important/changed list in the side bar. This is just so the user can mentally mark it as something that doesn't need to be worried about anymore. The mark will remain until the file object definition changes again.

_Q. Why visualise code geographically on a globe?_\
A. For flair.

---

_The preceding text was hand-written. The remainder of this README.md is AI-generated._

## Install

Needs Python 3.11 or later and Git. From a clone of this repository:

```
pip3 install -e .
```

For R support, use this instead. It builds a parser from GitHub, so it needs a C compiler:

```
pip3 install -e '.[r]'
```

## Use

```
wdyd .         # ensure a server is running, open a tab, exit
wdyd serve .   # run the server in the foreground, for debugging
wdyd status    # list the running servers
wdyd stop      # stop all running servers

wdyd wait .           # for coding agents: wait for messages, then print them
wdyd reply . 3 FILE   # for coding agents: answer message 3 with the text in a file
```

`.` is the directory to look at; any path will do.

Each directory has its own background server, listening on 127.0.0.1 only.

### Options

By default, the last commit (`HEAD`) is compared with the working tree.

| Option              | Meaning                               |
|---------------------|---------------------------------------|
| `--from REV`        | Compare from this Git revision        |
| `--to REV`          | Compare to this Git revision          |
| `--port N`          | Port to listen on (default: any free) |
| `--no-open`         | Do not open a browser tab             |
| `--highlights FILE` | Choose what is important              |
| `--plan FILE`       | Say how to go about the change        |

`serve` takes only the first three.

### Skill

An example skill is provided in `docs/example-skills/`. This will encourage the agent to run `wdyd` after every significant change. You should modify this skill to use your own criteria for launching the app. Copy its folder to `~/.claude/skills/` for Claude Code, or `~/.copilot/skills/` for
GitHub Copilot CLI.

### Highlights and plan

An agent gives these as JSON files, kept outside the repository. Highlights name what to mark
important (red), in place of wdyd's own rules. A plan is a list of steps for reviewing the change.

```json
{"src/shop/cart.py::Cart.total": "Discounts now apply before tax."}
```

```json
[{"text": "Start here.", "names": ["src/shop/cart.py::Cart.total"]}]
```

```
wdyd . --highlights /tmp/highlights.json --plan /tmp/plan.json
```

A name is `file::name`, `file::Class.method` or a file. Both files last until either option is
next given, or the comparison changes, such as after a commit.

### Questions and changes

Ask about code from the bottom of any code window; selected lines are quoted. You can also
request changes, which are sent together when you press Submit. Reload the page to see them.
Your agent has to be listening: ask it to run `wdyd wait .` in the background. What you send goes
to your agent, and so to whoever runs its model.

Accept marks code as done with. It is only a note to yourself, and like a requested change it turns
the code blue until the code changes.

### Which agents

Any agent that can write files and run commands, and for questions and changes, one that wakes
when a background command finishes. Tested only with Claude Code, on macOS; GitHub Copilot CLI
should work too.

## Icons

The logos are used in their own colours: Python (a trademark of the
[Python Software Foundation](https://www.python.org/community/logos/)),
JavaScript ([Christopher Williams](https://github.com/voodootikigod/logo.js), MIT),
CSS ([CSS-Next](https://github.com/CSS-Next/logo.css), CC0),
Markdown ([Dustin Curtis](https://github.com/dcurtis/markdown-mark), CC0) and
R ([The R Foundation](https://www.r-project.org/logo/), CC BY-SA 4.0).
The JSON and image icons are our own drawings.
