"""
Production server entry point.
Run: python server.py
  or: venv312/bin/uvicorn api:app --host 0.0.0.0 --port 8080
"""
import os
from pathlib import Path

# Load .env from project dir or ~/.openclaw/.env
try:
    from dotenv import load_dotenv
    local_env = Path(__file__).parent / ".env"
    if local_env.exists():
        load_dotenv(local_env)
    else:
        openclaw_env = Path.home() / ".openclaw" / ".env"
        if openclaw_env.exists():
            load_dotenv(openclaw_env)
except ImportError:
    pass

import uvicorn
from api import app  # noqa: F401

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    host = os.environ.get("HOST", "0.0.0.0")
    print(f"🚀 Starting Agentic Workflow Orchestrator on http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, reload=False, log_level="info")
