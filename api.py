"""
FastAPI REST API for the Agentic Workflow Orchestrator.

Endpoints:
  POST /api/workflows          - Upload/register a workflow from YAML text
  GET  /api/workflows          - List all workflows (scan workflows/ dir)
  GET  /api/workflows/{id}     - Get workflow YAML content
  POST /api/workflows/{id}/run - Execute workflow with input vars, returns run_id
  GET  /api/runs               - List all runs (from SQLite)
  GET  /api/runs/{run_id}      - Get run status + outputs
  GET  /api/runs/{run_id}/stream - SSE stream of live output
  DELETE /api/runs/{run_id}    - Delete a run record
  GET  /                       - Serve web UI (index.html)
"""
from __future__ import annotations

import io
import json
import os
import queue
import re
import sys
import threading
import traceback
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Generator, Iterator, List, Optional

import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

# Prefer system sqlite3; fall back to pysqlite3-binary if _sqlite3 C extension is missing
try:
    import sqlite3  # noqa: F811
    sqlite3.connect(":memory:").close()  # verify it actually works
except Exception:
    try:
        from pysqlite3 import dbapi2 as sqlite3  # type: ignore[no-redef]
    except ImportError:
        raise RuntimeError(
            "Neither sqlite3 nor pysqlite3-binary is available. "
            "Run: pip install pysqlite3-binary"
        )

# ── Constants ──────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent
WORKFLOWS_DIR = BASE_DIR / "workflows"
OUTPUT_DIR = BASE_DIR / "output"
DB_PATH = BASE_DIR / "runs.db"

WORKFLOWS_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

# ── App ────────────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Agentic Workflow Orchestrator",
    description="Multi-agent AI pipelines defined in YAML. Run cooperative CrewAI agents via REST.",
    version="1.0.0",
)

# ── Database ───────────────────────────────────────────────────────────────────

def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS runs (
                id          TEXT PRIMARY KEY,
                workflow_id TEXT NOT NULL,
                status      TEXT NOT NULL DEFAULT 'pending',
                started_at  TEXT,
                ended_at    TEXT,
                inputs      TEXT,
                output      TEXT,
                error       TEXT
            )
        """)
        conn.commit()


init_db()

# ── In-memory stream queues  (run_id → Queue[str | None]) ─────────────────────
_stream_queues: Dict[str, queue.Queue] = {}
_stream_lock = threading.Lock()


def _get_queue(run_id: str) -> queue.Queue:
    with _stream_lock:
        if run_id not in _stream_queues:
            _stream_queues[run_id] = queue.Queue()
        return _stream_queues[run_id]


def _drop_queue(run_id: str) -> None:
    with _stream_lock:
        _stream_queues.pop(run_id, None)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _workflow_id_from_filename(filename: str) -> str:
    """Strip extension, use stem as id."""
    return Path(filename).stem


def _load_workflow_meta(path: Path) -> Dict[str, Any]:
    """Read name/description/version from a workflow YAML."""
    try:
        with open(path) as f:
            raw = yaml.safe_load(f)
        wf = raw.get("workflow", {})
        # Collect template variables from the entire file
        text = path.read_text()
        variables = sorted(set(re.findall(r"\{(\w+)\}", text)))
        return {
            "id": _workflow_id_from_filename(path.name),
            "name": wf.get("name", path.stem),
            "description": wf.get("description", ""),
            "version": wf.get("version", "1.0.0"),
            "author": wf.get("author", ""),
            "tags": wf.get("tags", []),
            "variables": variables,
            "file": path.name,
        }
    except Exception as exc:
        return {
            "id": _workflow_id_from_filename(path.name),
            "name": path.stem,
            "description": f"(parse error: {exc})",
            "variables": [],
            "file": path.name,
        }


def _db_create_run(run_id: str, workflow_id: str, inputs: dict) -> None:
    with get_db() as conn:
        conn.execute(
            "INSERT INTO runs (id, workflow_id, status, started_at, inputs) VALUES (?, ?, ?, ?, ?)",
            (run_id, workflow_id, "pending", datetime.now(timezone.utc).isoformat(), json.dumps(inputs)),
        )
        conn.commit()


def _db_update_run(run_id: str, status: str, output: str = None, error: str = None) -> None:
    with get_db() as conn:
        conn.execute(
            "UPDATE runs SET status=?, ended_at=?, output=?, error=? WHERE id=?",
            (status, datetime.now(timezone.utc).isoformat(), output, error, run_id),
        )
        conn.commit()


def _db_set_running(run_id: str) -> None:
    with get_db() as conn:
        conn.execute("UPDATE runs SET status='running' WHERE id=?", (run_id,))
        conn.commit()


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    if d.get("inputs"):
        try:
            d["inputs"] = json.loads(d["inputs"])
        except Exception:
            pass
    return d


# ── Background execution ───────────────────────────────────────────────────────

class _StreamCapture(io.TextIOWrapper):
    """Wraps a queue so that print() calls go to the SSE queue."""

    def __init__(self, q: queue.Queue):
        self._q = q
        super().__init__(io.BytesIO(), encoding="utf-8")

    def write(self, s: str) -> int:
        if s and s.strip():
            self._q.put(s)
        return len(s) if s else 0

    def flush(self) -> None:
        pass


def _run_workflow_thread(run_id: str, workflow_id: str, variables: dict) -> None:
    """Execute the workflow in a background thread, streaming output to queue."""
    q = _get_queue(run_id)
    workflow_path = WORKFLOWS_DIR / f"{workflow_id}.yaml"
    if not workflow_path.exists():
        # Also try .yml
        workflow_path = WORKFLOWS_DIR / f"{workflow_id}.yml"

    if not workflow_path.exists():
        _db_update_run(run_id, "failed", error=f"Workflow file not found: {workflow_id}")
        q.put(f"ERROR: Workflow '{workflow_id}' not found\n")
        q.put(None)
        return

    # Load env from project .env
    _load_env()

    _db_set_running(run_id)
    q.put(f"[{datetime.now().strftime('%H:%M:%S')}] Starting workflow: {workflow_id}\n")
    q.put(f"[{datetime.now().strftime('%H:%M:%S')}] Variables: {json.dumps(variables)}\n")
    q.put("─" * 60 + "\n")

    # Redirect stdout so CrewAI verbose output is captured
    old_stdout = sys.stdout
    old_stderr = sys.stderr
    capture = _QueueWriter(q)

    try:
        sys.stdout = capture  # type: ignore[assignment]
        sys.stderr = capture  # type: ignore[assignment]

        from engine import WorkflowEngine

        engine = WorkflowEngine(verbose=True)
        result = engine.run(
            workflow_path=str(workflow_path),
            variables=variables,
            output_dir=str(OUTPUT_DIR),
            dry_run=False,
        )

        sys.stdout = old_stdout
        sys.stderr = old_stderr

        if result.success:
            final_output = result.output or ""
            if result.output_file:
                final_output += f"\n\n📄 Output file: {result.output_file}"
            _db_update_run(run_id, "completed", output=final_output)
            q.put("\n" + "═" * 60 + "\n")
            q.put(f"[{datetime.now().strftime('%H:%M:%S')}] ✅ Workflow completed successfully\n")
            if result.duration_seconds:
                q.put(f"Duration: {result.duration_seconds:.1f}s\n")
            if result.output_file:
                q.put(f"Output: {result.output_file}\n")
        else:
            err_text = "\n".join(result.errors)
            _db_update_run(run_id, "failed", error=err_text)
            q.put("\n" + "═" * 60 + "\n")
            q.put(f"[{datetime.now().strftime('%H:%M:%S')}] ❌ Workflow failed\n")
            q.put(f"Errors:\n{err_text}\n")

    except Exception as exc:
        sys.stdout = old_stdout
        sys.stderr = old_stderr
        tb = traceback.format_exc()
        _db_update_run(run_id, "failed", error=str(exc))
        q.put(f"\n[{datetime.now().strftime('%H:%M:%S')}] ❌ Exception: {exc}\n{tb}\n")
    finally:
        q.put(None)  # sentinel → stream ends


class _QueueWriter:
    """Write-only adapter that puts lines into a Queue."""

    def __init__(self, q: queue.Queue):
        self._q = q
        self._buf = ""

    def write(self, s: str) -> int:
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._q.put(line + "\n")
        return len(s)

    def flush(self) -> None:
        if self._buf:
            self._q.put(self._buf)
            self._buf = ""

    def isatty(self) -> bool:
        return False

    def fileno(self):
        raise io.UnsupportedOperation("fileno")


def _load_env():
    """Load .env from project or ~/.openclaw/.env."""
    try:
        from dotenv import load_dotenv
        local_env = BASE_DIR / ".env"
        if local_env.exists():
            load_dotenv(local_env, override=False)
        else:
            openclaw_env = Path.home() / ".openclaw" / ".env"
            if openclaw_env.exists():
                load_dotenv(openclaw_env, override=False)
    except ImportError:
        pass


# ── Pydantic request models ────────────────────────────────────────────────────

class WorkflowUpload(BaseModel):
    id: str
    content: str  # Raw YAML text


class RunRequest(BaseModel):
    variables: Dict[str, Any] = {}


# ══════════════════════════════════════════════════════════════════════════════
# Routes
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/", include_in_schema=False)
async def serve_ui():
    """Serve the single-page web UI."""
    html_path = BASE_DIR / "index.html"
    if not html_path.exists():
        raise HTTPException(404, "index.html not found")
    return FileResponse(str(html_path), media_type="text/html")


# ── Workflow endpoints ─────────────────────────────────────────────────────────

@app.get("/api/workflows", summary="List all workflows")
async def list_workflows():
    """Scan the workflows/ directory and return metadata for each workflow."""
    yamls = sorted(WORKFLOWS_DIR.glob("*.yaml")) + sorted(WORKFLOWS_DIR.glob("*.yml"))
    return [_load_workflow_meta(p) for p in yamls]


@app.get("/api/workflows/{workflow_id}", summary="Get workflow YAML content")
async def get_workflow(workflow_id: str):
    """Return the raw YAML content and parsed metadata for a workflow."""
    path = WORKFLOWS_DIR / f"{workflow_id}.yaml"
    if not path.exists():
        path = WORKFLOWS_DIR / f"{workflow_id}.yml"
    if not path.exists():
        raise HTTPException(404, f"Workflow '{workflow_id}' not found")
    content = path.read_text()
    meta = _load_workflow_meta(path)
    return {"id": workflow_id, "content": content, **meta}


@app.post("/api/workflows", status_code=201, summary="Upload/register a workflow")
async def create_workflow(body: WorkflowUpload):
    """Save a YAML workflow definition. Validates the YAML can be parsed."""
    # Sanitize id
    safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "_", body.id)
    if not safe_id:
        raise HTTPException(422, "Invalid workflow id")

    # Basic YAML parse check
    try:
        yaml.safe_load(body.content)
    except yaml.YAMLError as e:
        raise HTTPException(422, f"Invalid YAML: {e}")

    path = WORKFLOWS_DIR / f"{safe_id}.yaml"
    path.write_text(body.content)
    meta = _load_workflow_meta(path)
    return {"message": "Workflow saved", **meta}


@app.post("/api/workflows/{workflow_id}/run", status_code=202, summary="Execute a workflow")
async def run_workflow(workflow_id: str, body: RunRequest):
    """
    Start workflow execution in the background.
    Returns a run_id immediately. Poll GET /api/runs/{run_id} or stream SSE.
    """
    path = WORKFLOWS_DIR / f"{workflow_id}.yaml"
    if not path.exists():
        path = WORKFLOWS_DIR / f"{workflow_id}.yml"
    if not path.exists():
        raise HTTPException(404, f"Workflow '{workflow_id}' not found")

    run_id = str(uuid.uuid4())
    _db_create_run(run_id, workflow_id, body.variables)

    t = threading.Thread(
        target=_run_workflow_thread,
        args=(run_id, workflow_id, body.variables),
        daemon=True,
        name=f"run-{run_id[:8]}",
    )
    t.start()

    return {"run_id": run_id, "workflow_id": workflow_id, "status": "pending"}


# ── Run endpoints ──────────────────────────────────────────────────────────────

@app.get("/api/runs", summary="List all runs")
async def list_runs():
    """Return all run records from the database, newest first."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM runs ORDER BY started_at DESC"
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


@app.get("/api/runs/{run_id}", summary="Get a single run")
async def get_run(run_id: str):
    """Return status and outputs for a specific run."""
    with get_db() as conn:
        row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if not row:
        raise HTTPException(404, f"Run '{run_id}' not found")
    return _row_to_dict(row)


@app.get("/api/runs/{run_id}/stream", summary="SSE stream of live run output")
async def stream_run(run_id: str, request: Request):
    """
    Server-Sent Events stream for live workflow output.
    Emits text chunks as the workflow runs, then closes.
    """
    # Ensure run exists
    with get_db() as conn:
        row = conn.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()
    if not row:
        raise HTTPException(404, f"Run '{run_id}' not found")

    q = _get_queue(run_id)

    async def event_generator() -> Iterator[dict]:
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    chunk = q.get(timeout=0.3)
                    if chunk is None:  # sentinel
                        yield {"event": "done", "data": ""}
                        break
                    yield {"event": "message", "data": chunk}
                except queue.Empty:
                    # Check if run is already terminal and queue is dry
                    with get_db() as conn:
                        status_row = conn.execute(
                            "SELECT status FROM runs WHERE id=?", (run_id,)
                        ).fetchone()
                    if status_row and status_row["status"] in ("completed", "failed"):
                        yield {"event": "done", "data": ""}
                        break
                    # Send keepalive
                    yield {"event": "ping", "data": ""}
        finally:
            _drop_queue(run_id)

    return EventSourceResponse(event_generator())


@app.delete("/api/runs/{run_id}", summary="Delete a run record")
async def delete_run(run_id: str):
    """Remove a run from the database."""
    with get_db() as conn:
        row = conn.execute("SELECT id FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise HTTPException(404, f"Run '{run_id}' not found")
        conn.execute("DELETE FROM runs WHERE id=?", (run_id,))
        conn.commit()
    return {"message": "Run deleted", "run_id": run_id}
