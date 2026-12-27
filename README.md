# Terra Cognita

See a codebase, and changes to it, as a globe. It is for understanding code and judging
changes to it, especially changes made by coding agents. It only displays: it never edits
the repository or runs its code, and it works offline.

It reads Python, JavaScript (`.js`, `.mjs`, `.cjs`) and R (`.R`), each as its own set of
continents. Looking at R code does not need R.
Other files that change are listed beside the globe.

## Install

Needs Python 3.11 or later, Git and a C compiler (installing builds the R grammar from GitHub). It is developed on macOS; Windows has not been tested yet. From a clone of this repository:

```
pip3 install -e .
```

## Use

```
terracognita .         # ensure a server is running, open a tab, exit
terracognita serve .   # run the server in the foreground, for debugging
terracognita status    # list the running servers
terracognita stop      # stop all running servers
```

`.` is the directory to look at; any path will do. If a directory is itself called
`serve`, `status` or `stop`, write it as `./serve`.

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
- Highlights last until they are replaced, or until something else is compared, such as after
  a commit. An empty file, `{}`, means that nothing is urgent.
- If the page is already open, reload it.

This works with any agent that can write a file and run a command. It has been tested only
with Claude Code, on macOS.

## Icons

The logos are used in their own colours: Python (a trademark of the
[Python Software Foundation](https://www.python.org/community/logos/)),
JavaScript ([Christopher Williams](https://github.com/voodootikigod/logo.js), MIT),
CSS ([CSS-Next](https://github.com/CSS-Next/logo.css), CC0),
Markdown ([Dustin Curtis](https://github.com/dcurtis/markdown-mark), CC0) and
R ([The R Foundation](https://www.r-project.org/logo/), CC BY-SA 4.0).
The JSON and image icons are our own drawings.
