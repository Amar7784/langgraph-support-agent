# TicketPilot: an AI support agent with human approval (LangGraph)

[![CI](https://github.com/Amar7784/langgraph-support-agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Amar7784/langgraph-support-agent/actions/workflows/ci.yml)

An AI agent that works customer support tickets end to end: it **triages** the ticket, **plans** an investigation, **calls tools** to look up the customer, orders and policies, **proposes a resolution**, and **pauses for a human** before anything that moves money or hands work off. Simple questions are answered on their own.

Built with **LangGraph**, **FastAPI** and a pluggable LLM layer (OpenAI, Claude, Ollama, or a no-key offline mode), plus a small web page, a CLI, tests and a Dockerfile.

**Live demo:** [ticketpilot-ezxd.onrender.com](https://ticketpilot-ezxd.onrender.com). Pick a sample ticket or write your own, then approve or reject what the agent proposes. It uses the offline model, so no API key is involved, and your tickets stay private to your browser tab. It runs on Render's free plan, so the first visit after a quiet spell can take about a minute to wake up.

![Awaiting approval](docs/screenshots/01-awaiting-approval.png)

## What it shows

- **Multi-step planning:** a triage step classifies the ticket (category, priority) and writes a short plan. The agent then follows it, one tool call at a time, until it has the facts.
- **Tool calling:** five tools over a small help-desk backend: `lookup_customer`, `list_orders`, `get_order`, `check_refund_eligibility`, `search_help_center`. The LLM decides which to call and with what arguments.
- **Read-only tools, guarded writes:** the LLM can only *read*. Refunds, replacements and escalations are not tools; they run in a separate `execute` step, and only after a person approves.
- **Human-in-the-loop with LangGraph `interrupt()`:** the run pauses at `human_review`, its state is saved by the checkpointer, and it resumes when the reviewer approves, rejects or edits the reply (from the web page, the API or the CLI).
- **Deterministic policy checks on top of the LLM:** every proposal is checked in code (refund over the policy maximum, order belonging to someone else, no eligibility check run). Flags are shown to the reviewer.
- **When to ask a human:** refunds, replacements, escalations, urgent tickets and anything with a policy flag go to review. Tracking questions, how-to answers and polite "no, but here's the warranty" replies go straight out.
- **Safety limits:** a cap on agent and tool round trips, typed structured outputs (Pydantic), clean 502s on provider errors, 409 when a ticket is reviewed twice, input validation.
- **Provider-agnostic:** swap the model with one environment variable. The default offline mock lets the agent, API, UI and tests run with no API key.
- **Production basics:** FastAPI with typed request models, non-root Docker image with a health check, a public demo mode, tickets that survive restarts, 46 automated tests.

## Screenshots

| Approved: refund executed | Answered without approval | Refund declined by policy | Urgent dispute escalated for review |
|---|---|---|---|
| ![Approved](docs/screenshots/02-approved.png) | ![Auto-resolved](docs/screenshots/03-auto-resolved.png) | ![Declined](docs/screenshots/04-refund-declined-by-policy.png) | ![Escalation](docs/screenshots/05-urgent-escalation.png) |

The screenshots use the default offline mock model (`LLM_PROVIDER=mock`), so the replies come from templates. Set a real provider to get model-written triage, plans and replies. See [docs/example-runs.md](docs/example-runs.md) for terminal runs.

## Architecture

```mermaid
flowchart LR
    T([New ticket]) --> TR[triage<br/>category, priority, plan]
    TR --> AG[agent<br/>LLM with tools]
    AG -->|tool calls| TO[tools<br/>customer, orders,<br/>refund policy, help center]
    TO --> AG
    AG -->|has the facts<br/>or hit the round limit| RS[resolve<br/>proposal + policy checks]
    RS -->|reply only| FI[finalize]
    RS -->|refund, replacement,<br/>escalation, urgent, flags| HR{{human_review<br/>interrupt and wait}}
    HR -->|approve| EX[execute<br/>refund / replace / escalate]
    HR -->|reject| FI
    EX --> FI
    FI --> D([Reply sent or<br/>handed to a person])
```

The graph state holds the ticket, the triage result, the message history (tool calls and results), the proposal, the review decision and the outcome. A checkpointer saves it after every step, keyed by ticket ID, which is what lets a run pause for hours at `human_review` and resume later. `GET /api/graph` returns the live graph as Mermaid.

| Layer | File | Notes |
|---|---|---|
| Config | `app/config.py` | `pydantic-settings`, reads env vars or `.env` |
| Backend | `app/desk.py` | Customers, orders, help articles, refund policy (30 days, 60 for damaged items), and the write actions |
| Tools | `app/tools.py` | The five read-only tools the agent can call |
| Prompts | `app/prompts.py` | Triage, agent and resolution prompts in one place |
| Graph | `app/graph.py` | LangGraph `StateGraph`: nodes, routing, `interrupt()`, policy checks |
| Models | `app/llm.py`, `app/mock_llm.py` | `mock`, `openai` (and any OpenAI-compatible API), `anthropic`, `ollama` |
| Service | `app/service.py` | Runs and resumes tickets, turns graph state into API responses |
| API + UI | `app/main.py`, `app/static/` | FastAPI app and a plain HTML/CSS/JS page |
| CLI | `app/cli.py` | Run a ticket in the terminal and approve at the prompt |

## Quick start

Requires Python 3.10+.

```bash
git clone https://github.com/Amar7784/langgraph-support-agent.git
cd langgraph-support-agent
python3 -m venv .venv && source .venv/bin/activate   # Windows: py -m venv .venv, then .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://localhost:8000 and click a sample ticket. No API key or `.env` file is needed: the default `LLM_PROVIDER=mock` runs offline.

Or run it from the terminal:

```bash
python -m app.cli --sample damaged          # asks you to approve the refund
python -m app.cli --sample tracking         # answered without approval
python -m app.cli --email maya.chen@example.com --subject "Glass set cracked" --body "My ORD-1018 arrived cracked"
```

### With Docker

```bash
docker compose up --build
```

Compose publishes the app on `127.0.0.1` only, so nobody else on your network can open it. To share it, set `API_TOKEN` to a random value of 32+ characters (`python3 -c "import secrets; print(secrets.token_urlsafe(32))"`) in `.env`, then change the port in `docker-compose.yml`. Outside Compose, the image refuses to start without that token unless `DEMO_MODE=true`. The page asks for the token once and remembers it in the browser.

## Run it as a public demo

`DEMO_MODE=true` makes TicketPilot safe to put on the open internet with the offline model and no API key:

- Every visitor gets a private help desk tied to their browser tab: their own copy of the sample customers and orders, their own tickets and agent runs, and their own (simulated) refunds, replacements and escalations. Nobody else can see them, and they are deleted after `DEMO_SESSION_MINUTES` (60 by default).
- Limits: `DEMO_MAX_TICKETS` tickets per visitor (15), `DEMO_TICKETS_PER_MINUTE` new tickets per address (10) and `DEMO_MAX_SESSIONS` desks at once (50). When the demo is full, the visitor holding the most sessions loses their oldest one, so nobody can push the others out.
- Visitors are told apart by address. On Render that comes from Cloudflare; elsewhere it is the connection's own address, so behind another proxy set `CLIENT_IP_HEADER` to the header that proxy sets (for example `X-Forwarded-For`), or all visitors share one limit.
- `PROJECT_URL`, `AUTHOR_NAME` and `AUTHOR_URL` add links to the sidebar.

It runs comfortably on a 512 MB free instance (about 90 MB at rest).

## Use a real LLM

Run `cp .env.example .env`, set `LLM_PROVIDER` in it and restart:

| Provider | Settings |
|---|---|
| OpenAI | `LLM_PROVIDER=openai`, `OPENAI_API_KEY`, `OPENAI_MODEL` (default `gpt-4o-mini`) |
| OpenAI-compatible (Groq, Together, OpenRouter, LM Studio) | as above plus `OPENAI_BASE_URL` |
| Claude | `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` |
| Ollama (local) | `LLM_PROVIDER=ollama`, `OLLAMA_MODEL` (pick one with tool calling, such as `llama3.1` or `qwen2.5`), `OLLAMA_BASE_URL` |

The graph, tools, policy checks and approval step stay the same. Only the model changes.

## API

| Method | Path | What it does |
|---|---|---|
| `POST` | `/api/tickets` | Submit `{email, subject, body}`. Runs the agent until it finishes or pauses for review. |
| `GET` | `/api/tickets` | List tickets with status (`awaiting_review`, `resolved`, `rejected`, `failed`). |
| `GET` | `/api/tickets/{id}` | Triage, plan, every tool call with its result, the proposal and the outcome. |
| `POST` | `/api/tickets/{id}/review` | `{approved: bool, reply?: str, note?: str}`. Resumes the paused run. |
| `GET` | `/api/desk/actions` | Refunds, replacements and escalations actually carried out. |
| `GET` | `/api/graph` | The compiled graph as Mermaid. |
| `GET` | `/api/samples`, `/api/health` | Sample tickets, health and active provider. |

Interactive docs at http://localhost:8000/docs. Set `API_TOKEN` to require `Authorization: Bearer <token>` on every `/api/*` route except health.

```bash
curl -s -X POST localhost:8000/api/tickets -H 'content-type: application/json' \
  -d '{"email":"maya.chen@example.com","subject":"Blender arrived broken","body":"ORD-1042 arrived cracked, refund please"}'
# -> {"ticket_id":"T-1A2B3C","status":"awaiting_review","proposal":{"action":"refund","amount":89.0,...},...}

curl -s -X POST localhost:8000/api/tickets/T-1A2B3C/review -H 'content-type: application/json' -d '{"approved":true}'
# -> {"status":"resolved","outcome":{"action_result":{"refund_id":"RF-0001","amount":89.0,...},...}}
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest
ruff check .
```

46 tests cover the refund policy, tool outputs, triage, the full pause-approve-execute flow, rejection, edited replies, auto-resolution, the tool-loop cap, policy flags, the API (401, 404, 409, 422, 502), the public demo mode (private desks, limits, faked addresses), a ticket that waits for review across a restart, and that each real provider plugs into the graph. They use the offline mock, so they need no key or network.

## Taking it to production

- Tickets already survive restarts with `CHECKPOINT_DB` (LangGraph's SQLite checkpointer). For several replicas, swap in the Postgres checkpointer: `build_graph` takes any `BaseCheckpointSaver`.
- Point the methods in `app/desk.py` at your CRM, order system and billing API (Zendesk, Shopify, Stripe...). The tools and graph don't change.
- Send the approved reply through your help desk or email provider in the `finalize` step.
- Add per-user sign-in and record who approved what.
- Trace runs with LangSmith or OpenTelemetry.

## Project layout

```
app/
  config.py  desk.py  tools.py  prompts.py  graph.py  demo.py
  llm.py  mock_llm.py  service.py  main.py  cli.py  schemas.py
  static/    index.html, app.js, style.css
data/        customers.json, orders.json, sample_tickets.json, kb/*.md (sample data)
docs/        screenshots/, example-runs.md
scripts/     take_screenshots.py
tests/
```

All customers, orders and emails in `data/` are made up.

## License

MIT
