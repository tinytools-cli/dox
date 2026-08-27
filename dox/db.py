import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

# Resolution order: $DOX_DB_PATH override, else a per-user data dir
# (~/.dox/dox.db), so a pip-installed copy doesn't try to write into
# site-packages -- same reasoning as tix's own DB_PATH.
_default_dir = Path.home() / ".dox"
_default_dir.mkdir(parents=True, exist_ok=True)
DB_PATH = Path(os.environ.get("DOX_DB_PATH") or (_default_dir / "dox.db"))

# dox deliberately reads tix's own db to know what projects exist and where
# their files live -- one project registry, not two to keep in sync. Same
# resolution tix itself uses ($TIX_DB_PATH override, else ~/.tix/tix.db) so
# this works against any tix install, not just one laid out a specific way.
TIX_DB_PATH = Path(os.environ.get("TIX_DB_PATH") or (Path.home() / ".tix" / "tix.db"))

TYPES = ("runbook", "architecture-decision", "project-summary", "retro", "meeting-notes")

# Single source of truth for cli.py (agent-facing), web.py (human-facing
# dashboard), AND the required-section check -- a template defined in more
# than one place would drift the moment one side changed independently.
# Each section carries a hint (what actually belongs there, shown as a
# placeholder) and whether it's required. Elevated per Guillermo, 2026-08-27:
# a bare "## Outcome" header taught nothing; a hint does.
SECTIONS = {
    "runbook": [
        {"name": "Purpose", "hint": "Why this exists -- what breaks or what you're doing without it.", "required": True},
        {"name": "Steps", "hint": "Numbered, in order. Someone who's never done this should be able to follow it.", "required": True},
        {"name": "Rollback", "hint": "How to undo this if it goes wrong.", "required": False},
        {"name": "Owner", "hint": "Who to ask when this is stale or breaks.", "required": False},
    ],
    "architecture-decision": [
        {"name": "Context", "hint": "The constraint or problem that forced a decision at all.", "required": True},
        {"name": "Decision", "hint": "What was actually chosen -- one clear statement, not a survey.", "required": True},
        {"name": "Alternatives considered", "hint": "What else was on the table, and why it lost.", "required": False},
        {"name": "Consequences", "hint": "What this makes harder or easier later, on purpose.", "required": False},
    ],
    "project-summary": [
        {"name": "Outcome", "hint": "What actually resulted, in one or two sentences -- not a wall of context.", "required": True},
        {"name": "What shipped", "hint": "The concrete list -- code, docs, tickets closed.", "required": False},
        {"name": "What we did NOT do", "hint": "Scope deliberately left out, and why.", "required": False},
        {"name": "Open questions", "hint": "Anything unresolved that someone else needs to decide.", "required": True},
    ],
    "retro": [
        {"name": "What went well", "hint": "Specific, not generic -- name the thing that actually worked.", "required": True},
        {"name": "What didn't", "hint": "The real friction, not a softened version of it.", "required": False},
        {"name": "What we're changing", "hint": "A concrete change, not just an observation.", "required": True},
    ],
    "meeting-notes": [
        {"name": "Attendees", "hint": "Who was actually there.", "required": True},
        {"name": "Discussion", "hint": "What was actually said, not just topics listed.", "required": False},
        {"name": "Decisions", "hint": "What was decided, stated as a fact, not a maybe.", "required": False},
        {"name": "Action items", "hint": "Who does what, by when.", "required": True},
    ],
}

TEMPLATES = {
    t: "".join(f"## {s['name']}\n\n_{s['hint']}_\n\n" for s in sections)
    for t, sections in SECTIONS.items()
}

REQUIRED_SECTIONS = {
    t: [s["name"] for s in sections if s["required"]]
    for t, sections in SECTIONS.items()
}

SECTION_HINTS = {
    t: {s["name"]: s["hint"] for s in sections}
    for t, sections in SECTIONS.items()
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    type TEXT NOT NULL,
    project TEXT NOT NULL,
    author TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    path TEXT NOT NULL UNIQUE,
    epic_key TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_docs_project ON docs(project);
CREATE INDEX IF NOT EXISTS idx_docs_type ON docs(type);
"""


class DoxError(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_conn()
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def tix_project_folder(project):
    """Look up a project's folder straight from tix's own db -- the one place
    that mapping is allowed to live. Raises if tix's db is missing or the
    project isn't registered there; dox has no project registry of its own."""
    if not TIX_DB_PATH.exists():
        raise DoxError(f"tix's database not found at {TIX_DB_PATH} -- is tix installed on this machine?")
    conn = sqlite3.connect(TIX_DB_PATH)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT folder FROM projects WHERE name = ? COLLATE NOCASE OR key = ? COLLATE NOCASE",
        (project, project),
    ).fetchone()
    conn.close()
    if not row:
        raise DoxError(f"no such tix project '{project}' -- register it first with 'tix project add'")
    if not row["folder"]:
        raise DoxError(f"tix project '{project}' has no folder set -- dox needs somewhere to put its docs")
    return row["folder"]


def resolve_epic(epic_key):
    """Look up an epic's project and title from tix, so 'dox new --epic NS-27'
    doesn't also need a redundant --project. Raises if the key doesn't exist
    or isn't an epic -- a doc claiming to document a story/task/bug is a typo,
    not a feature."""
    if not TIX_DB_PATH.exists():
        raise DoxError(f"tix's database not found at {TIX_DB_PATH}")
    conn = sqlite3.connect(TIX_DB_PATH)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT ticket_key, type, title, project FROM tickets WHERE ticket_key = ? COLLATE NOCASE",
        (epic_key,),
    ).fetchone()
    conn.close()
    if not row:
        raise DoxError(f"no such tix ticket '{epic_key}'")
    if row["type"] != "epic":
        raise DoxError(f"'{epic_key}' is a {row['type']}, not an epic -- --epic only takes an epic key")
    return {"project": row["project"], "title": row["title"]}


def list_tix_projects():
    """All registered tix projects with a folder set -- what the 'new doc'
    modal offers, not just projects that already happen to have a doc."""
    if not TIX_DB_PATH.exists():
        return []
    conn = sqlite3.connect(TIX_DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT name FROM projects WHERE folder != '' ORDER BY name COLLATE NOCASE").fetchall()
    conn.close()
    return [r["name"] for r in rows]


def slugify(title):
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug or "untitled"


def add_doc(title, type_, project, author, tags, body, epic_key=""):
    if type_ not in TYPES:
        raise DoxError(f"'{type_}' is not a doc type -- choose one of: {', '.join(TYPES)}")
    if not author:
        raise DoxError("--by is required (or set $TIX_AGENT) -- a doc with no author is unreadable history")

    folder = Path(tix_project_folder(project)) / "docs"
    folder.mkdir(parents=True, exist_ok=True)

    slug = slugify(title)
    path = folder / f"{slug}.md"
    n = 2
    while path.exists():
        path = folder / f"{slug}-{n}.md"
        n += 1

    ts = now()
    frontmatter = (
        "---\n"
        f"title: {title}\n"
        f"type: {type_}\n"
        f"project: {project}\n"
        f"author: {author}\n"
        f"tags: {tags}\n"
        f"epic_key: {epic_key}\n"
        f"created_at: {ts}\n"
        "---\n\n"
    )
    path.write_text(frontmatter + body)

    conn = get_conn()
    conn.execute(
        "INSERT INTO docs (title, type, project, author, tags, path, epic_key, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (title, type_, project, author, tags, str(path), epic_key, ts, ts),
    )
    conn.commit()
    conn.close()
    return path


def update_doc(doc_id, title=None, tags=None, body=None):
    """Human-facing edit path (the dashboard), separate from add_doc (agent-facing
    creation). Rewrites the frontmatter with any changed fields, preserves the
    rest -- author and created_at never change on an edit, same as tix notes
    are append-only rather than rewritten history. There is no separate
    'edited by' field for v1: this is a human editing through the dashboard,
    not a second agent identity to track."""
    d = get_doc(doc_id)
    if not d:
        raise DoxError(f"no such doc '#{doc_id}'")
    p = Path(d["path"])
    if not p.exists():
        raise DoxError("file missing on disk -- run 'dox reindex'")

    new_title = title if title is not None else d["title"]
    new_tags = tags if tags is not None else d["tags"]
    new_body = body if body is not None else p.read_text().split("\n---\n\n", 1)[-1]
    ts = now()

    frontmatter = (
        "---\n"
        f"title: {new_title}\n"
        f"type: {d['type']}\n"
        f"project: {d['project']}\n"
        f"author: {d['author']}\n"
        f"tags: {new_tags}\n"
        f"epic_key: {d['epic_key']}\n"
        f"created_at: {d['created_at']}\n"
        "---\n\n"
    )
    p.write_text(frontmatter + new_body)

    conn = get_conn()
    conn.execute(
        "UPDATE docs SET title = ?, tags = ?, updated_at = ? WHERE id = ?",
        (new_title, new_tags, ts, doc_id),
    )
    conn.commit()
    conn.close()
    return get_doc(doc_id)


def list_docs(project=None, type_=None, tag=None, author=None):
    conn = get_conn()
    q = "SELECT * FROM docs WHERE 1=1"
    args = []
    if project:
        q += " AND project = ? COLLATE NOCASE"
        args.append(project)
    if type_:
        q += " AND type = ?"
        args.append(type_)
    if tag:
        q += " AND tags LIKE ?"
        args.append(f"%{tag}%")
    if author:
        q += " AND author = ? COLLATE NOCASE"
        args.append(author)
    q += " ORDER BY updated_at DESC"
    rows = conn.execute(q, args).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_doc(doc_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM docs WHERE id = ?", (doc_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def search_docs(text):
    """Live grep over the tracked files, not an indexed body -- the catalog only
    ever holds metadata, so this can never go stale against a file someone
    edited outside dox (see DOX-1's rationale)."""
    conn = get_conn()
    rows = conn.execute("SELECT * FROM docs ORDER BY updated_at DESC").fetchall()
    conn.close()
    needle = text.lower()
    hits = []
    for r in rows:
        d = dict(r)
        p = Path(d["path"])
        if not p.exists():
            continue
        content = p.read_text(errors="ignore")
        if needle in content.lower() or needle in d["title"].lower() or needle in d["tags"].lower():
            hits.append((d, content))
    return hits


def reindex():
    """Rebuild the catalog by rescanning every registered tix project's docs/
    folder for frontmatter'd markdown files. Upserts by path rather than
    wiping the table -- an earlier version did DELETE + re-INSERT, which
    reassigned every doc a new autoincrement id on every run, silently
    breaking any reference to 'doc #N' after the very next reindex. Caught by
    actually running it twice and comparing ids, not by reasoning about it.
    The catalog is still never the source of truth -- a deleted/corrupted
    dox.db is always fully recoverable by running this, ids and all, as long
    as the files themselves are intact."""
    if not TIX_DB_PATH.exists():
        raise DoxError(f"tix's database not found at {TIX_DB_PATH}")
    tix_conn = sqlite3.connect(TIX_DB_PATH)
    tix_conn.row_factory = sqlite3.Row
    projects = tix_conn.execute("SELECT name, folder FROM projects WHERE folder != ''").fetchall()
    tix_conn.close()

    found = {}
    for proj in projects:
        docs_dir = Path(proj["folder"]) / "docs"
        if not docs_dir.is_dir():
            continue
        for md in docs_dir.glob("*.md"):
            meta = parse_frontmatter(md.read_text(errors="ignore"))
            if meta:
                found[str(md)] = meta

    conn = get_conn()
    existing_paths = {r["path"] for r in conn.execute("SELECT path FROM docs").fetchall()}

    for path_str, meta in found.items():
        stat = Path(path_str).stat()
        ts = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO docs (title, type, project, author, tags, path, epic_key, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(path) DO UPDATE SET title=excluded.title, type=excluded.type, "
            "project=excluded.project, author=excluded.author, tags=excluded.tags, "
            "epic_key=excluded.epic_key, updated_at=excluded.updated_at",
            (meta.get("title", Path(path_str).stem), meta.get("type", ""), meta.get("project", ""),
             meta.get("author", ""), meta.get("tags", ""), path_str, meta.get("epic_key", ""),
             meta.get("created_at", ts), ts),
        )

    gone = existing_paths - set(found.keys())
    for path_str in gone:
        conn.execute("DELETE FROM docs WHERE path = ?", (path_str,))

    conn.commit()
    conn.close()
    return len(found)


def parse_frontmatter(content):
    """Deliberately not YAML -- flat key: value lines only, no dependency
    needed for something this simple."""
    if not content.startswith("---\n"):
        return None
    end = content.find("\n---", 4)
    if end == -1:
        return None
    block = content[4:end]
    meta = {}
    for line in block.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta
