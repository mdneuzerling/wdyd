# Terra Cognita

A personal tool for understanding a codebase and judging changes to it, especially changes made by coding agents. The code appears as a globe, coloured by what changed. It never edits code or runs an LLM. An agent says what is urgent with `--highlights`; the reader asks it questions, accepts code and requests changes from the page, and it makes the changes. Nothing may depend on one agent harness: agents use only the command line.

## Working here

```
pip3 install -e '.[dev,r]'             # system Python; never use a virtual environment
terracognita . [--from REV] [--to REV] # dogfood on this repo
python3 -m pytest -q
python3 tests/movement.py              # how far land moves on synthetic trees, with no references
```

- Python changes need a server restart (`terracognita stop`, or debug with `terracognita serve .`); files in `web/` only need a reload.
- **No test runs the page's JavaScript.** After editing `web/`, load the page in a real or headless browser and check for console errors.
- Commit only when asked.

## Layout of the code

- `src/terracognita/` (core): `snapshot` → `diff` → `layout` (with `arrange`, `shapes`) → `geometry` → `world` → `server`. `references` draws dependency lines, `source` makes the code-window diffs, `highlights` replaces the rules on what is urgent with an agent's choice, `messages` carries what the reader sends to an agent and its answers back, `review` keeps what is accepted and requested, `store` is the files both use.
- `src/terracognita_python/`: the Python plugin (tree-sitter for structure, Jedi for references).
- `src/terracognita_javascript/`: the JavaScript plugin (tree-sitter and its own import resolver; no type inference).
- `src/terracognita_r/`: the R plugin (tree-sitter; a package's `R/` files share names). Containers are files. R is never needed or run. Optional: it is left out unless the `r` extra is installed (`NEEDS` in the package).
- Plugins are subprocesses sharing `src/terracognita_plugin/`. Protocol: `docs/plugin-schema.md` and `schema.json`.
- `src/terracognita/web/`: plain JS with vendored MapLibre. No Node build step. `agent.js` polls the server for messages and decisions; `questions.js` is the foot of a code window, `log.js` the change log.

## Rules

- Keep code small and readable; the owner reads it. Add nothing to the UI that wasn't asked for, and they are now trimming it.
- Lean on libraries for solved problems (e.g. Pygments for highlighting).
- A new language uses tree-sitter; its own tooling only if the lines are not good enough.
- No lines between languages.
- Nothing Python-specific in the core, including test detection and security patterns (`tests/test_boundary.py` enforces this, even in comments).
- Runs offline: no CDNs, remote fonts or tile servers. Server binds to 127.0.0.1.
- Never write into the analysed repository or execute its code.
- All colours come from `web/theme.json`, light and dark. Logos keep their own.
- Accepting is only the reader's own note that something needs no more of their attention. The changes are already in the working tree, and no harness has a notion of accepting them, so it is never sent. All the reader can ask of an agent is more changes, or to put something back.
- Never rely on colour alone, except the state circles in the side panel. Grey unchanged, orange changed, red urgent (with reasons), blue accepted or change requested. Blue is tied to a fingerprint of the code the reader saw: once the code differs, it goes. Selection is teal.

## How the globe works

- The project is the world. A module is a continent; packages get no land or label. A module or class is exactly the sum of what is inside it.
- UI wording uses the plugin's terms (module, class, function), not "continent" or "city".
- Heavily dependent things are placed side by side. The owner chose this over a stable layout; the same code must still give the same globe.
- Prefer rounded shapes and more sea over long thin land. A module is one connected piece.
- Borders: thick between objects, thin between class members.
- A selection survives reload and is centred.

## Known gaps

- Some objects within a module still come out as narrow wedges.
- Tracing references before layout makes loading slow (about 4s on this repo at first, 1–3s on reload).
- References carried over between analyses can differ from a fresh one, as Jedi infers through unchanged files.
- Untested on large repositories.
- JavaScript calls through objects are mostly missed or guessed. TypeScript and JSX files are not analysed.
- R lines miss what is decided as it runs; S4 and reference classes are plain variables.
