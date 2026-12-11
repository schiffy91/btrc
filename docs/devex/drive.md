# btrc-drive

`bin/btrc-drive` drives a live btrc app from outside the process. It starts
the app with `BTRC_DRIVER_SOCK` set, injects input through `UIAppDriver`
(clicks, drags, trackpad gestures, keys, resize sweeps), takes screenshots,
compares pixels, reads UI telemetry and checks frame budgets. It also reaches
the app's command system: list commands and queries, invoke them, undo and
redo, read the history, the document digest, the revision and the command
journal. A journey runner plays one CUJ through commands and again through
real input and compares what the command journal recorded.

The source is `src/devex/driver/`: `btrc_drive.py` (transport, sessions,
input scenarios, the CLI and the stdio MCP server), `command_channel.py`
(the command-channel client) and `cuj.py` (journeys). It is Python with no
third-party dependencies.

## Commands

| Command | What it does |
| --- | --- |
| `run <scenario.json> --binary <app>` | Runs an input scenario and checks telemetry budgets. |
| `cuj <journey.toml> --binary <app>` | Runs a journey through commands, then through input, and compares the journals. `--pass commands` or `--pass input` runs one pass only. |
| `cmd <endpoint> <method> [json]` | Sends one raw driver request. |
| `diff <before.png> <after.png>` | Compares two screenshots. |
| `commands` | Lists the app's commands and its queries, as two lists. |
| `command <name> [json]` | Invokes a command. `--expect-revision N` makes it stale unless the document is at revision N; `--confirm TOKEN` answers a confirmation. Exits 1 unless the outcome is `done`. |
| `query <name> [json]` | Runs a query. |
| `undo`, `redo` | Moves one history step. Exits 1 when there was nothing to move. |
| `history` | Prints the steps, the position, the save point and the dirty flag. |
| `digest` | Prints the document digest and revision. |
| `revision` | Prints the document revision and history position. |
| `journal [--since N]` | Prints journal entries from seq N on. |
| `mcp [--socket <endpoint>]` | Serves all of the above as MCP tools over stdio. |

The command-channel verbs take `--socket <endpoint>` and default to
`BTRC_DRIVER_SOCK`. They print the app's reply as JSON.

```sh
btrc-drive command clip.split '{"clip": "c1", "beat": 4.0}'
btrc-drive query clip.list
btrc-drive undo && btrc-drive digest
```

## Transports

The driver endpoint is a Unix socket path on macOS and Linux and
`tcp://127.0.0.1:<port>` on Windows, where `run`, `cuj` and `mcp`'s
`launch_app` pick TCP by default. `--transport tcp` forces TCP anywhere, so
the Windows path can be tested on a Mac or Linux machine. Both carry the same
newline-delimited JSON.

A TCP session gets a fresh random `BTRC_DRIVER_TOKEN`. btrc-drive exports it
to the app and sends it as a top-level `token` field in every request; the
verbs read it from the environment. The app-side check belongs in
`UIAppDriver` and is not built yet (see [Status](#status)), so today the token
travels but nothing refuses a request without it.

The AppKit and shim drivers serve one client at a time. While `btrc-drive mcp`
or a running journey holds the connection, other clients wait.

## Keys

A `key` step names a key: a letter or digit, `return`, `escape`,
`backspace`, `tab`, `space`, punctuation by name or character (`minus` or
`-`), `capslock`, `f1` to `f12`, `printscreen`, `scrolllock`, `pause`,
`insert`, `delete`, `home`, `end`, `pageup`, `pagedown`, the arrows (`left`
or `arrowleft`), `kp_enter`, `menu`, and the modifiers `shift`, `control`
(`ctrl`), `alt` (`option`), `command` (`meta`, `super`, `gui`) and their
`right` forms (`rightshift`, `rightctrl`, `rightalt`, `rightgui`). Case does
not matter. A step with only one character of `text` uses that character's
key.

Every name is a physical key of a US ANSI keyboard.
`src/stdlib/UI/Native/DriverKeys.h` holds its USB HID usage and the scan code
of the same key in each platform's namespace, and the injected event carries
the `AppScanCode` a real press would: `APP_SCAN_MAC_VIRTUAL` on macOS, XKB
keycodes on Wayland, AT set 1 on Windows, HID usages on iOS and evdev codes on
Android. Apps that forward raw keys, such as a VM console or an emulator, can
be driven this way. On macOS a modifier arrives as flags-changed events, as it
does from a keyboard. The web provider has no scan-code namespace, so its key
events carry none.

## The command channel

The stdlib commands design
(`~/.cache/btrc/clones/m2/evidence/qa/stdlib-commands-design.md`, sections 6
and 7) gives every user action a named command in `Library.Core.Commands`, one
undo history per document and a journal of invocations. An app that calls
`UIAppDriver.attachCommands(commands)` answers the methods below on its driver
endpoint. This is the contract btrc-drive is written against.

Requests use the driver's envelope, `{"id", "method", "params", "token"?}`.
Replies use `{"id", "ok", "error"?}` with the fields below beside `ok`. An app
without a command channel answers `unknown driver method`, which btrc-drive
reports as a missing `UIAppDriver.attachCommands`.

| Method | Params | Reply fields |
| --- | --- | --- |
| `commands` | none | `commands`: every spec as `{name, title, summary, kind, inputSchema?, enabled?, checked?, reason?, idempotent?}`; `kind` is `EDIT`, `VIEW`, `ACTION`, `DESTRUCTIVE` or `QUERY` |
| `command` | `name`, `arguments`, `expectRevision?`, `confirm?` | `outcome` and the case's fields: `done` (`result`, `position`, `revision`), `rejected` (`reason`), `stale` (`revision`), `needs-confirmation` (`token`, `summary`), `pending` (`job`), `failed` (`message`) |
| `query` | `name`, `arguments` | `result`, `revision` |
| `undo`, `redo` | none | as `command`; `rejected` when there is nothing to move |
| `history` | none | `steps` (`{position, title, source, sizeBytes?}`), `position`, `savedPosition`, `dirty` |
| `digest` | none | `digest` (a string), `revision` |
| `revision` | none | `revision`, `position` |
| `journal` | `since` | `entries` with `seq >= since`, each `{seq, name, args, source, position, outcome?}`; `next`, the seq of the next entry |

The design lists `commands`, `command`, `query`, `undo`, `redo`, `history`
and `digest` as driver aliases. `revision` and `journal` are additions this
tool needs; the next section proposes their shapes.

### Proposal to `Library.Core.Commands`: `revision` and `journal`

This is btrc-drive's proposal to the `m2/ui-foundation` work for the two
methods the design does not yet list. btrc-drive and its test fixture
implement it today; when `Library.Core.Commands` lands with different names or
fields, btrc-drive changes to match, and this section records what was agreed.

`revision` reads where the document stands without running anything:

```json
{"id": 7, "ok": true, "revision": 12, "position": 4}
```

- `revision` is `IDocument.revision`, the monotonic counter only the
  dispatcher advances (design section 6). btrc-drive requires an integer.
- `position` is the undo history's current step id, the same value `history`
  returns as `position` and `Done` carries. It tells "undid back to the save
  point" apart from "a different edit with the same count", which `revision`
  alone cannot.
- Journeys use it to prove a query left the revision alone and to label
  states; a `digest` reply also carries `revision`, so `revision` is the cheap
  form when no digest is needed.

`journal` reads the `CommandJournal` observer's records from a cursor:

```json
{"id": 8, "ok": true, "next": 5, "entries": [
  {"seq": 3, "name": "clip.split", "args": {"clip": "c1", "beat": 4.0},
   "source": "BUTTON", "position": 4, "outcome": "done"},
  {"seq": 4, "name": "history.undo", "args": {}, "source": "DRIVER",
   "position": 3, "outcome": "done"}
]}
```

- Params are `{"since": N}`; the reply holds every entry with `seq >= N` in
  order, and `next` is the `seq` the next entry will get. A client polls with
  `since = next` and never misses or repeats an entry. `since = 0` returns
  what the app still holds.
- `seq` is a per-process counter starting at 0 that the journal assigns, so
  entries stay ordered when two invocations share a position (a rejected
  command does not move it). It is not persisted.
- `name`, `args`, `source` and `position` are the design's journal line
  (section 7, `{name, args, source, position}`). `args` are the arguments as
  the dispatcher validated them, so a menu and the driver record the same
  JSON for the same action. `source` is a `CommandSource` name.
- `outcome` is optional: the outcome case in lower case with dashes (`done`,
  `rejected`, `stale`, `needs-confirmation`, `pending`, `failed`). When both
  runs of a journey carry it, they must agree.
- Undo and redo are entries named `history.undo` and `history.redo`, so a
  journal replays the session exactly. Queries are not journaled.
- An app may cap what it keeps; entries below the oldest held `seq` are simply
  absent. btrc-drive reads only the entries of the journey it is running.

btrc-drive needs `revision` (integer) from `revision`, and `entries` (list)
and `next` (integer) from `journal`; every entry needs `name`, and `source`
for binding equivalence. The rest is compared when present.

Journal sources are the design's `CommandSource` names: `MENU`, `SHORTCUT`,
`BUTTON`, `CONTEXT_MENU`, `GESTURE`, `INSPECTOR`, `DIALOG`, `PALETTE`, `MCP`,
`DRIVER`, `CLI`, `SCRIPT` and `INTERNAL`. Undo and redo are journaled as
`history.undo` and `history.redo`.

## Journeys

A journey is a TOML file (or JSON, when the name ends in `.json`) with
`[[step]]` tables. `cuj` starts the app, runs every step with action steps
going through `command`, and quits. It starts the app again, runs the steps
with action steps going through their `input` form, and quits. Each run starts
from a fresh process, so both begin with the same document. Then it compares,
step by step, what the journal gained:

- Both runs must record the same command names in the same order, with equal
  arguments. `args_tolerance` allows numbers to differ, for drags that land
  near a value; `compare_args = false` skips the arguments.
- For a step with both a `command` and an `input`, every entry in the command
  run must come from `DRIVER`, no entry in the input run may, and when the
  step names a `source` the input run must use it.
- An input run that records nothing for such a step means the control changed
  state outside the command system or is not wired to a command.

```toml
name = "split a clip"
args = ["--open", "fixtures/two-clips.btrdaw"]
undo_check = true

[[step]]
name = "split"
command = "clip.split"
arguments = { clip = "c1", beat = 4.0 }
input = [ { action = "click", role = "button", title = "Split" } ]
source = "BUTTON"
history = 1
label = "split"

[[step]]
assert = "query"
query = "clip.list"
expect = { count = 3 }

[[step]]
name = "delete"
command = "clip.delete"
arguments = { clip = "c1b" }
input = [ { action = "key", key = "backspace" } ]
source = "SHORTCUT"

[[step]]
assert = "digest"
differs = "split"

[[step]]
action = "screenshot"
path = "after-delete.png"
```

Journey keys: `name`, `args` (app arguments), `env`, `timeout_sec` (per
pass), `budgets` (as in `run`), `undo_check`, `settle_ms`, `foreground`,
`watchdog_fail`, `metal_debug` and the steps. Unknown keys fail the journey
before any app starts.

Step types:

| Step | Keys | Runs |
| --- | --- | --- |
| Action | `command`, `arguments`, `input` (a list of driver actions, as in `run`), `source`, `history`, `undo_check`, `settle_ms`, `compare_args`, `args_tolerance`, `label`, `name` | `command` in the command run and `input` in the input run. A step with only one of them runs it in both. |
| Assertion | `assert = "query"` with `query`, `arguments`, `expect` (every key in `expect` must match the result) | Both runs. Also fails when the query moved the revision. |
| | `assert = "digest"` or `"revision"` with `equals` or `differs` naming a label | Both runs. |
| | `assert = "history"` with `dirty`, `count` or both | Both runs. |
| Driver | `action` and its parameters, as in `run` scenarios | Both runs. |

A `label` on any step saves the digest and revision after it; `start` is the
state before the first step. `history = N` requires the step to add exactly N
history steps, so a drag must add one. With `undo_check`, after an action
step that changed the digest, `undo` must restore the digest from before the
step and `redo` the one after it. Undo-check entries are left out of the
journal comparison.

Input is asynchronous, so in the input run btrc-drive polls the journal after
each action step until it holds as many new entries as the command run
recorded, or for two seconds (`settle_ms` raises that). With `--pass input`
alone there is no count to wait for, so it waits for one entry. The report
(`--report`) holds each run's steps, entries and telemetry, and one
`equivalence` row per action step with both runs' entries and any problems.

## MCP

`btrc-drive mcp` serves its own tools (`launch_app`, the input and capture
verbs, `compare_screenshots`, telemetry, and the command-channel verbs) and,
once an app is launched or attached with `--socket`, the app's commands and
queries as tools of their own. Their `inputSchema` comes from the app;
queries carry `readOnlyHint` and `DESTRUCTIVE` commands `destructiveHint`. An
app tool whose name collides with one of btrc-drive's gets an `app.` prefix.
A call whose outcome is not `done` returns `isError: true`.

## Status

Landed in btrc-drive:

- the verbs, the journey runner, the MCP tools and the app-tool proxy;
- the TCP token on the client side;
- tests in `tests/unit/python/test_btrc_drive_commands.py`, against
  `tests/unit/python/fixtures/driver_command_app.py`, a stand-in app that
  answers this contract. Every live test runs over the Unix socket and over
  TCP. `test_ui_telemetry_and_driver.py` also runs a real AppKit app over TCP
  and checks that a journey against an app with no command channel fails with
  a clear message.

Waiting for `Library.Core.Commands` and `UIAppDriver.attachCommands` (the
`m2/ui-foundation` work):

- the app side of every method above, and the token check in `UIAppDriver`;
- a journey against a real app's commands, and each app's `tests/cuj/`
  journeys;
- agreement on the `revision` and `journal` proposal above.
