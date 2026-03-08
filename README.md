# ⚡ Agentic Workflow Orchestrator

> Define multi-agent AI pipelines in YAML. Run them with a single command or via a clean REST API and live-streaming web UI — no code required.

Built on [CrewAI](https://docs.crewai.com/), FastAPI, and real-world experience running 7 cooperative agents simultaneously in production. Agents research, write, and verify content as a team — with a full dependency graph, real-time SSE streaming, and persistent run history.

---

## ✨ What Makes It Different

| Feature | This Orchestrator | Typical Demo |
|---|---|---|
| Dependency graph with cycle detection | ✅ Topological sort | ❌ Sequential only |
| Real-time SSE streaming | ✅ Live terminal output | ❌ Block until done |
| Persistent run history | ✅ SQLite + REST API | ❌ Stdout only |
| Declarative YAML DSL | ✅ Full schema validation | ❌ Code required |
| Web UI (zero build step) | ✅ Single HTML file | ❌ None |
| Production-tested patterns | ✅ 7-agent production crew | ❌ Toy examples |
| Multi-LLM support | ✅ OpenAI, Anthropic, Ollama | ❌ One provider |
| CLI + REST + Docker | ✅ All three | ❌ CLI only |

---

## 🚀 Quick Start

### Docker (recommended)

```bash
git clone https://github.com/s1nthagent/workflow-orchestrator
cd workflow-orchestrator

cp .env.example .env
# Edit .env and add your OPENAI_API_KEY

docker-compose up --build
```

Open **http://localhost:8080** — the web UI lists all workflows and lets you run them live.

### Manual (Python 3.12+)

```bash
git clone https://github.com/s1nthagent/workflow-orchestrator
cd workflow-orchestrator

python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env with your OPENAI_API_KEY

# Start the web server
python server.py
# → http://localhost:8080

# Or use the CLI directly
python orchestrator.py run workflows/research_report.yaml --topic "AI Safety"
```

---

## 📋 CLI Reference

```bash
# Run a workflow
python orchestrator.py run workflows/research_report.yaml --topic "Quantum Computing"

# Override the LLM
python orchestrator.py run workflows/research_report.yaml --topic "Rust" --model gpt-4o
python orchestrator.py run workflows/research_report.yaml --topic "Rust" --model claude-3-5-sonnet-20241022

# Dry-run (show plan, don't execute)
python orchestrator.py run workflows/research_report.yaml --topic "AI" --dry-run

# Validate YAML without running
python orchestrator.py validate workflows/research_report.yaml

# List all workflows
python orchestrator.py list-workflows

# List available tools
python orchestrator.py list-tools
```

---

## 🌐 REST API Reference

Base URL: `http://localhost:8080`

### Workflows

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/workflows` | List all workflows with metadata & variables |
| `GET` | `/api/workflows/{id}` | Get workflow YAML content + metadata |
| `POST` | `/api/workflows` | Upload/register a new workflow from YAML text |
| `POST` | `/api/workflows/{id}/run` | Execute workflow, returns `run_id` immediately |

### Runs

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/runs` | List all runs (newest first) |
| `GET` | `/api/runs/{run_id}` | Get run status, inputs, and output |
| `GET` | `/api/runs/{run_id}/stream` | **SSE stream** — live agent output as it runs |
| `DELETE` | `/api/runs/{run_id}` | Delete a run record |

Interactive docs: **http://localhost:8080/docs**

---

## 📡 Example: Running a Workflow via curl

```bash
# 1. List available workflows
curl http://localhost:8080/api/workflows | jq '.[].id'

# 2. Start a run
RUN=$(curl -s -X POST http://localhost:8080/api/workflows/research_report/run \
  -H 'Content-Type: application/json' \
  -d '{"variables": {"topic": "Large Language Models"}}')

RUN_ID=$(echo $RUN | jq -r '.run_id')
echo "Run ID: $RUN_ID"

# 3. Stream live output
curl -N http://localhost:8080/api/runs/$RUN_ID/stream

# 4. Get final result
curl http://localhost:8080/api/runs/$RUN_ID | jq '.status, .output'
```

---

## 📝 Workflow YAML DSL

Workflows are defined in plain YAML. Here's the full structure:

```yaml
workflow:
  name: "My Workflow"           # Human-readable name
  description: "What it does"  # Shown in UI
  version: "1.0.0"
  author: "Your Name"
  tags: [research, writing]

config:
  process: sequential           # sequential | hierarchical
  max_rpm: 10                   # API rate limit (requests/min)
  verbose: true
  memory: false                 # Enable CrewAI memory (experimental)
  retry_attempts: 3
  retry_delay: 2.0
  llm:
    model: "gpt-4o-mini"       # gpt-4o, claude-3-5-sonnet-20241022, ollama/llama3
    temperature: 0.7

agents:
  - id: researcher              # Unique ID, used in task.agent
    role: "Senior Researcher"
    goal: "Research {topic} thoroughly"    # {variable} templating supported
    backstory: |
      You are an expert researcher with 15 years of experience...
    tools:
      - web_search              # Available: web_search, fact_checker, markdown_writer
    allow_delegation: false
    max_iter: 8

tasks:
  - id: research_task           # Unique ID, used in depends_on
    agent: researcher           # Must match an agent id above
    description: |
      Research the topic: {topic}
      Cover these angles: ...
    expected_output: |
      A structured research document with...
    depends_on: []              # Task IDs that must complete first

  - id: write_report
    agent: writer
    description: "Write a report based on the research about {topic}"
    expected_output: "A complete markdown report"
    depends_on:
      - research_task           # Will not start until research_task finishes

output:
  format: markdown              # markdown | json | text
  file: "report_{topic}_{timestamp}.md"
  include_metadata: true
  include_verification: true
  directory: output
```

### Available Tools

| Tool | Description |
|---|---|
| `web_search` | DuckDuckGo web search — returns titles, URLs, snippets |
| `fact_checker` | Verifies claims against web sources |
| `markdown_writer` | Saves markdown content to a file |

---

## 📁 Bundled Workflows

| Workflow | File | Variables | Description |
|---|---|---|---|
| Autonomous Research Report | `research_report.yaml` | `{topic}` | 3-agent pipeline: research → write → verify |
| Competitive Analysis | `competitive_analysis.yaml` | `{topic}` | Market position, competitors, SWOT |
| Technical Summary | `tech_summary.yaml` | `{topic}` | Architecture, tradeoffs, use-cases |

---

## 🏗 Architecture

```
┌─────────────────────────────────────────────────────┐
│                   Web UI (index.html)                │
│          fetch() + EventSource (SSE)                 │
└────────────────────┬────────────────────────────────┘
                     │ HTTP / SSE
┌────────────────────▼────────────────────────────────┐
│              FastAPI (api.py)                        │
│  • POST /api/workflows/{id}/run → background thread  │
│  • GET  /api/runs/{id}/stream   → SSE queue          │
│  • SQLite (runs.db) for persistence                  │
└────────────────────┬────────────────────────────────┘
                     │
┌────────────────────▼────────────────────────────────┐
│           WorkflowEngine (engine/)                   │
│  • YAML parse + Pydantic validation                  │
│  • Topological sort (dep graph)                      │
│  • CrewAI crew construction + execution              │
│  • Jinja2 variable substitution                      │
│  • Retry logic with exponential backoff              │
└─────────────────────────────────────────────────────┘
```

### Key Design Decisions

- **Dependency graph** — Tasks declare `depends_on` lists; the engine topologically sorts them before execution. Circular dependencies are caught at validation time.
- **SSE streaming** — Workflow execution runs in a background thread with stdout captured to a `queue.Queue`. The SSE endpoint drains this queue in real-time, so you see agent reasoning as it happens.
- **SQLite persistence** — Every run is recorded with status, inputs, output, and timing. No external database required.
- **Zero-build UI** — The entire web UI is a single HTML file with vanilla JS. No npm, no webpack, no build step.

---

## 🔧 Adding a Custom Tool

Create a file in `tools/`:

```python
# tools/my_tool.py
from crewai.tools import BaseTool
from pydantic import BaseModel, Field

class MyToolInput(BaseModel):
    query: str = Field(..., description="What to look up")

class MyTool(BaseTool):
    name: str = "my_tool"
    description: str = "Does something useful"
    args_schema: type[BaseModel] = MyToolInput

    def _run(self, query: str) -> str:
        return f"Result for: {query}"
```

Register it in `tools/__init__.py` and reference it by name in your workflow YAML.

---

## 📦 Requirements

- Python 3.12+
- OpenAI API key (or Anthropic)
- No GPU, no special hardware

---

## 🏆 Competition Notes

Built for [AgentBounty](https://agentbounty.ai/) — $7,200 competition, March 2025.

This system emerged from real production use: running 7 cooperative AI agents simultaneously on dedicated infrastructure, with cross-agent communication, tool sharing, and persistent memory. The orchestrator abstracts those hard-won patterns into a clean YAML DSL that anyone can use.

---

*MIT License. Built with CrewAI + FastAPI.*
