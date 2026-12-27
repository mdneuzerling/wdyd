# Plugin protocol, version 1

A plugin reports facts about code in one language. The core decides what they mean:
states, colours and places on the globe never appear in a plugin message.

The core starts each plugin as a subprocess and keeps it running. Every plugin is sent
every file and answers for its own language, so nothing links one language to another.
Symbol IDs must differ between plugins: the JavaScript plugin ends folder IDs with `/`,
and the R plugin with `/:r`. Each request is one line
of JSON on stdin, and each reply is one line of JSON on stdout. Stderr is free for
logging. A plugin must never write to `root`. The machine-readable schema of the replies
is [`schema.json`](../src/terracognita/schema.json).

## Requests

| Request | Reply |
|---|---|
| `{"op": "describe"}` | `schema_version`, `language`, `label`, `suffixes`, `icon`, `ignore_dirs` |
| `{"op": "structure", "root", "files"}` | `files`, `symbols`, `dependencies` |
| `{"op": "references", "root", "files", "symbols", "gone"}` | `edges`, `unresolved` |
| `{"op": "links", "root", "files", "paths"}` | `links` |

- `root` is an absolute directory. `files` lists every file in the snapshot, relative to
  `root`, with `/` separators.
- `label` names the language to the reader, and `icon` is an image, as a `data:` URI,
  shown beside files that end in one of `suffixes`.
- `imports` is false for a language with no imports between files. Any reference from one
  file to another then draws a line between the two. It defaults to true.
- `ignore_dirs` names directories to skip when there is no Git to say what is ignored.
- `references` takes symbol IDs and returns what those symbols refer to **and** what
  refers to them. It is separate because it is slow. `gone` lists the names of removed
  definitions, so that mentions of them are still looked up.
- `links` takes files and returns the names in them that can be followed to a definition.
- A request that fails gets `{"error": "message"}`. The plugin keeps running.

## Files

Every file in the request appears in the reply, so nothing is silently dropped.

| `role` | Meaning |
|---|---|
| `source` | Parsed. Its symbols go on the globe |
| `test` | Parsed. Its symbols have `test: true` and do not go on the globe |
| `manifest` | Declares dependencies |
| `unsupported` | Not understood by this plugin |

`problem` is null, or the first `line` that could not be read and a `message`. A file with
a problem reports only its own container symbol, not a guess at its contents.

## Symbols

| Field | Meaning |
|---|---|
| `id` | Stable and unique. Opaque to the core. Must not depend on line numbers or order |
| `parent` | Another symbol's `id`, or null at the top. Always a strict tree |
| `kind` | `container`, `type`, `callable` or `value` |
| `term` | What the language calls it, such as `module` or `method`. Shown to the reader; the core never acts on it |
| `name` | Short name for labels |
| `file` | File that holds it, or null for a directory with no code of its own |
| `spans` | `[first, last]` lines, one pair for each definition |
| `test` | True if it is test code |
| `constant` | True for a value that is not meant to change while running |
| `security` | Security-sensitive code inside it: `rule`, `message`, `line` |

### Hashes

Each symbol has three. None of them covers child symbols, so a change is reported once, at
the innermost symbol.

| Hash | Changes when |
|---|---|
| `signature` | The way other code uses it changes: parameters, types, base classes |
| `body` | Anything else that affects behaviour changes. For a value, this is the value |
| `text` | Anything at all changes, including comments. Whitespace may be ignored |

If only `text` differs, the change is negligible.

## Dependencies

Third-party packages. `file` is where the package is declared or imported. `symbol` is the
importing symbol, or null for a manifest.

## Edges and unresolved names

An edge runs from the code that mentions something (`source`) to what it mentions
(`target`). `kind` is `calls`, `inherits`, `imports` or `uses`.

| `confidence` | Meaning |
|---|---|
| `high` | Exactly one definition was found |
| `medium` | One of several possible definitions |
| `low` | No definition was found, but only one symbol has this name |

`unresolved` lists names, mentioned by the requested symbols, for which no definition was
found at all. The core uses it to spot references to removed code.

## Links

A link is a name in a file that leads to exactly one definition in the snapshot. `file`,
`line` and `column` (characters from the start of the line, from 0) say where it is, `name`
is the text found there, and `target` is a symbol ID that has code to show. A plugin leaves
out names it is not sure of, and names that are being defined.
