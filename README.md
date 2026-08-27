<img src="docs/logo.jpg" alt="dox" width="96">

# dox

Agent-speed CLI + dashboard for markdown docs -- [tix](https://github.com/tinytools-cli/tix)'s
sibling for documentation. Same philosophy: CLI-first, minimal, no reinventing what already
works well.

Docs are plain markdown files that live inside your project's own repo (a `docs/` folder), not a
second copy of the content in some database -- git already gives you history, diffing, and blame
for free. dox adds a fast SQLite catalog on top for cross-project search and listing, and searches
the tracked files live rather than an indexed body, so search can never go stale against a file
someone edited outside dox.

See [CHANGELOG.md](CHANGELOG.md) for what's new in each release.

## Requires tix

dox reads [tix](https://github.com/tinytools-cli/tix)'s own database to know which projects exist
and where their files live -- one project registry, not two to keep in sync. Install and register
at least one tix project before using dox.

## Install

```
pip install .
```

This gives you `dox` (the CLI) and `dox-web` (the optional dashboard, on
`http://127.0.0.1:8793` by default).

For local development, install it editable instead so code changes take effect immediately:

```
pip install -e .
```

Data lives in `~/.dox/dox.db` (SQLite) by default. Override with `DOX_DB_PATH=/some/path.db`
if you want it somewhere else. dox finds tix's database the same way tix finds its own --
`~/.tix/tix.db` by default, override with `TIX_DB_PATH`.

## Quickstart

Create a doc from a template, tied to a tix project:

```
dox new "Why we chose SQLite over Postgres" --type architecture-decision --project "My Project"
```

`--type` picks a template with the sections that kind of doc actually needs -- see "Doc types"
below. `--by`/`$TIX_AGENT` sets the author, same convention as tix's own `--by`.

List, read, search:

```
dox list
dox show 1
dox search "sqlite"
```

Check whether a doc's required sections actually have content, not just headers:

```
dox check 1
```

Never blocks -- a warning signal, same philosophy as `tix guard check`.

Rebuild the catalog at any time (safe -- it's never the source of truth, the files are):

```
dox reindex
```

## Doc types

Five to start, each with a template and a couple of required sections `dox check` looks for:

| Type | For | Required sections |
|---|---|---|
| `runbook` | how to do or fix a specific thing | Purpose, Steps |
| `architecture-decision` | what was chosen, and why | Context, Decision |
| `project-summary` | what shipped and what's still open | Outcome, Open questions |
| `retro` | what worked, what to change | What went well, What we're changing |
| `meeting-notes` | what was said and decided | Attendees, Action items |

Each template section ships with a hint explaining what actually belongs there -- not just a
bare header to fill in blind.

## tix integration

`dox new --epic NS-27` resolves the project and a default title straight from a tix epic, instead
of repeating yourself. And closing a tix epic with no doc linked to it prints a one-line nudge
suggesting you document it -- never a hard block, just a reminder, the same way tix's own inbox
notification works. That piece lives in tix itself (from v0.2.7 on) and activates automatically
once it can see a dox installation.

## Web dashboard

`dox-web` serves a browsable dashboard at `http://127.0.0.1:8793`: search and filter across every
project's docs, rendered markdown with a table of contents and clickable tix ticket-key mentions,
and a full editor (create, edit, `/` to insert a template) for humans who'd rather not do this
from a terminal.

Point it at your own tix dashboard for the ticket-key links with `TIX_DASHBOARD_URL`
(default `http://127.0.0.1:8791`):

```
TIX_DASHBOARD_URL=https://tix.example.com dox-web
```

## Design notes

**The catalog is never the source of truth.** It's metadata only (title, type, project, author,
tags, path) rebuilt at any time by rescanning every registered tix project's `docs/` folder.
Deleting or corrupting `dox.db` is fully recoverable with `dox reindex`, as long as the files
themselves are intact.

**A hint left unfilled still counts as empty.** `dox check` compares a section's content against
its own template hint -- leaving "_What actually resulted..._" in place isn't the same as writing
something, even though the section technically isn't blank.

**No hard gates.** Templates and `dox check` are guidance, not enforcement -- consistent with
tix's own "nudge before you block" instinct.

## License

MIT -- see [LICENSE](LICENSE).
