#!/usr/bin/env python3
"""dox -- agent-speed CLI for markdown docs, tix's sibling for documentation.

Docs are git-tracked markdown files living inside each tix project's own repo
(a docs/ folder), not a second copy of the content -- git already gives
history/diffing/blame for free. dox adds a fast SQLite catalog on top for
cross-project listing and filtering, and searches the tracked files live
rather than an indexed body, so search can never go stale against a file
someone edited outside dox.
"""
import os
import re
import sys
from pathlib import Path

import click

from . import db as doxdb

doxdb.init_db()

TEMPLATES = doxdb.TEMPLATES
REQUIRED_SECTIONS = doxdb.REQUIRED_SECTIONS


def resolve_by(by):
    return by if by is not None else os.environ.get("TIX_AGENT", "")


def die_on_dox_error(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except doxdb.DoxError as e:
        click.echo(str(e), err=True)
        raise SystemExit(1)


def fmt_row(d):
    tags = f" [{d['tags']}]" if d.get("tags") else ""
    epic = f" ^{d['epic_key']}" if d.get("epic_key") else ""
    # id shows as "#N", never "DOX-N" -- DOX is already tix's project key for
    # dox's own development work, and "DOX-1" the doc would be indistinguishable
    # from DOX-1 the tix ticket (found by actually looking at the output, not
    # by reasoning about it in advance).
    return f"#{d['id']:<4} {d['project']:<14} {d['type']:<22} {d['title']}{epic}{tags} @{d['author']}"


@click.group()
def cli():
    """dox -- agent-speed CLI for markdown docs, tix's sibling for documentation."""


@cli.command()
@click.argument("title", required=False, default=None)
@click.option("--type", "type_", required=True, type=click.Choice(doxdb.TYPES),
              help="selects a starting template with the sections that type needs.")
@click.option("--project", default=None, help="must already be a registered tix project. "
                                                "Not needed if --epic is given -- resolved from the epic instead.")
@click.option("--by", default=None, help="author -- defaults to $TIX_AGENT if set.")
@click.option("--tags", default="")
@click.option("--epic", "epic_key", default="", help="tix epic key this doc documents, e.g. NS-27 -- "
                                                       "resolves --project and a default title from the epic.")
def new(title, type_, project, by, tags, epic_key):
    """Create a new doc from its type's template."""
    if epic_key:
        epic = die_on_dox_error(doxdb.resolve_epic, epic_key)
        project = project or epic["project"]
        title = title or epic["title"]
    if not project:
        click.echo("--project is required (or pass --epic to resolve it automatically)", err=True)
        raise SystemExit(1)
    if not title:
        click.echo("a title is required (or pass --epic to use the epic's own title)", err=True)
        raise SystemExit(1)
    author = resolve_by(by)
    body = TEMPLATES[type_]
    path = die_on_dox_error(doxdb.add_doc, title, type_, project, author, tags, body, epic_key)
    click.echo(f"created {path}")


@cli.command("list")
@click.option("--project", default=None)
@click.option("--type", "type_", default=None, type=click.Choice(doxdb.TYPES))
@click.option("--tag", default=None)
@click.option("--author", default=None)
def list_(project, type_, tag, author):
    """List docs, optionally filtered."""
    rows = doxdb.list_docs(project, type_, tag, author)
    if not rows:
        click.echo("no docs")
        return
    for d in rows:
        click.echo(fmt_row(d))


@cli.command()
@click.argument("doc_id", type=int)
def show(doc_id):
    """Print a doc's metadata and full content."""
    d = doxdb.get_doc(doc_id)
    if not d:
        click.echo(f"no such doc '#{doc_id}'", err=True)
        raise SystemExit(1)
    click.echo(fmt_row(d))
    click.echo(f"path: {d['path']}")
    click.echo(f"created: {d['created_at']}  updated: {d['updated_at']}")
    click.echo("")
    p = Path(d["path"])
    if p.exists():
        click.echo(p.read_text())
    else:
        click.echo("(file missing on disk -- run 'dox reindex')", err=True)


def empty_sections(body, required, type_=None):
    """A section counts as empty if its '## Header' is immediately followed
    (modulo blank lines) by the next '## ' header or end of file, OR if the
    only thing there is the template's own unfilled hint (someone who leaves
    "_What actually resulted..._" in place hasn't written anything either,
    even though the section technically isn't blank). A warning signal,
    never a reason to refuse anything."""
    hints = doxdb.SECTION_HINTS.get(type_, {}) if type_ else {}
    empty = []
    for name in required:
        m = re.search(rf"^##\s+{re.escape(name)}\s*$", body, re.MULTILINE)
        if not m:
            empty.append(f"{name} (section not found)")
            continue
        rest = body[m.end():]
        next_header = re.search(r"^##\s+", rest, re.MULTILINE)
        content = rest[:next_header.start()] if next_header else rest
        content = content.strip()
        hint = hints.get(name)
        if not content or (hint and content == f"_{hint}_"):
            empty.append(name)
    return empty


@cli.command()
@click.argument("doc_id", type=int)
def check(doc_id):
    """Warn about required sections that are still empty -- never blocks,
    just tells you what a reader would find missing."""
    d = doxdb.get_doc(doc_id)
    if not d:
        click.echo(f"no such doc '#{doc_id}'", err=True)
        raise SystemExit(1)
    p = Path(d["path"])
    if not p.exists():
        click.echo("(file missing on disk -- run 'dox reindex')", err=True)
        raise SystemExit(1)
    required = REQUIRED_SECTIONS.get(d["type"], [])
    if not required:
        click.echo("no required-section rules for this type")
        return
    body = p.read_text()
    empty = empty_sections(body, required, d["type"])
    if not empty:
        click.echo("looks complete -- every required section has content")
        return
    click.echo(f"{len(empty)} required section(s) still empty:")
    for name in empty:
        click.echo(f"  - {name}")


@cli.command()
@click.argument("text")
def search(text):
    """Full-text search across every project's docs, with a preview snippet."""
    hits = doxdb.search_docs(text)
    if not hits:
        click.echo("no matches")
        return
    for d, content in hits:
        click.echo(fmt_row(d))
        snippet = " ".join(content.split())[:120]
        click.echo(f"         {snippet}...")


@cli.command()
def reindex():
    """Rebuild the catalog from scratch by rescanning every registered tix
    project's docs/ folder. Always safe -- the catalog is never the source
    of truth, the files are."""
    n = die_on_dox_error(doxdb.reindex)
    click.echo(f"reindexed {n} doc(s)")


if __name__ == "__main__":
    cli()
