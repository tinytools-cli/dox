import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db as doxdb

doxdb.init_db()

app = FastAPI(title="dox")

# Where the dashboard should link ticket-key mentions (TI-59 etc) -- a private
# fleet's own tix URL, not something dox can know on its own. Configurable so
# the public version doesn't ship one machine's private hostname.
TIX_DASHBOARD_URL = os.environ.get("TIX_DASHBOARD_URL", "http://127.0.0.1:8791")


class DocIn(BaseModel):
    title: str
    type: str
    project: str
    author: str
    tags: str = ""
    epic_key: str = ""
    body: str = ""


class DocPatch(BaseModel):
    title: Optional[str] = None
    tags: Optional[str] = None
    body: Optional[str] = None


@app.get("/api/docs")
def api_list(project: Optional[str] = None, type: Optional[str] = None,
             tag: Optional[str] = None, author: Optional[str] = None, q: Optional[str] = None):
    if q:
        return [{**d, "snippet": " ".join(content.split())[:200]} for d, content in doxdb.search_docs(q)]
    return doxdb.list_docs(project, type, tag, author)


@app.get("/api/docs/{doc_id}")
def api_get(doc_id: int):
    d = doxdb.get_doc(doc_id)
    if not d:
        raise HTTPException(404, f"no such doc '#{doc_id}'")
    p = Path(d["path"])
    d["content"] = p.read_text() if p.exists() else None
    return d


@app.get("/api/projects")
def api_projects():
    return doxdb.list_tix_projects()


@app.get("/api/types")
def api_types():
    return {"types": list(doxdb.TYPES), "templates": doxdb.TEMPLATES}


@app.get("/api/config")
def api_config():
    return {"tix_dashboard_url": TIX_DASHBOARD_URL}


@app.post("/api/docs")
def api_add(d: DocIn):
    try:
        path = doxdb.add_doc(d.title, d.type, d.project, d.author, d.tags, d.body, d.epic_key)
    except doxdb.DoxError as e:
        raise HTTPException(400, str(e))
    conn_row = [row for row in doxdb.list_docs() if row["path"] == str(path)]
    return conn_row[0] if conn_row else {"path": str(path)}


@app.put("/api/docs/{doc_id}")
def api_update(doc_id: int, patch: DocPatch):
    try:
        return doxdb.update_doc(doc_id, patch.title, patch.tags, patch.body)
    except doxdb.DoxError as e:
        raise HTTPException(400, str(e))


@app.post("/api/reindex")
def api_reindex():
    try:
        n = doxdb.reindex()
    except doxdb.DoxError as e:
        raise HTTPException(400, str(e))
    return {"reindexed": n}


static_dir = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=static_dir), name="static")


def main():
    import os
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("DOX_WEB_PORT", "8793")))


@app.get("/")
def index():
    return FileResponse(static_dir / "index.html")
