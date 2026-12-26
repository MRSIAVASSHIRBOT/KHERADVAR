# KHERADVAR

**Local-first modular intelligence and orchestration platform for the FARASOO, SIA and DANIK ecosystem**

KHERADVAR provides a locally operated AI workspace with an authenticated API, operator UI, task/job lifecycle, policy and approval boundaries, model-provider adapters, memory and knowledge components, registered tools, agent/workflow planning, integrations and media/video intelligence modules.

**Current product identity:** KHERADVAR. The GitHub repository is `MRSIAVASSHIRBOT/KHERADVAR`. The Python package and selected internal compatibility identifiers retain the legacy `mr-siavash-hub-ai` name; those identifiers are not the product's current name.

> This is a modular application with typed and policy-controlled capabilities, not an unrestricted autonomous shell. A module, API route or roadmap document is not evidence that a provider, device, external account or production deployment is currently connected.

## Product role

KHERADVAR is the central coordination and shared-intelligence layer of the ecosystem. It owns the central task/policy model, private workspace services and cross-project integration contracts. The connected products retain their own responsibilities:
- FARASOO: public web platform and learning/editorial experience.
- SIA: device-local Windows/Android operations and device permissions.
- DANIK: Telegram transport, command routing and user-facing bot interaction.
- KHERADVAR: central orchestration, shared capabilities, policy, memory/knowledge and integration contracts.

KHERADVAR does not replace the local safety controls of SIA or the Telegram access controls of DANIK. Integrations use versioned authenticated contracts rather than direct access to another product's database.

## Implemented application surface

### Authenticated API and operator UI
- FastAPI application with OpenAPI documentation.
- Local operator interface served from /ui/.
- API documentation at /docs.
- Health/readiness endpoints.
- Owner account bootstrap and bearer-session authentication.
- Protected routes for tasks, jobs, policy, approvals, models, tools, devices, memory, knowledge, projects, content, media and integrations where their routers are enabled.
- Standardized request validation and error handling.

The initial owner setup is restricted to loopback in the local-first configuration and becomes unavailable after the owner account is created. The documented default session lifetime is 12 hours. Authentication and trusted-proxy settings must be reviewed before exposing the service beyond the local machine.

### Task and job lifecycle
- Typed task records and explicit task status transitions.
- Durable SQLite-backed task state.
- Separate pull-driven worker process for queued work.
- Worker leases/fencing and bounded retry/recovery behavior.
- Cancellation and status inspection.
- Audit records for important state changes.
- One-time owner approval/rejection bound to a fingerprint of task identity, type, risk class and description.
- Rejected tasks enter a terminal state; invalid state transitions are rejected.

The job lifecycle layer records and governs task state. It does not itself execute arbitrary shell commands.

### Agent planning and workflow coordination
The source contains goal analysis, GPI work-order creation, AWI planning, capability-gap detection, dependency-aware plans, plan revision, evidence evaluation and workflow orchestration components.

Implemented planning surfaces can structure a goal into a validated work order and plan with scope, constraints, dependencies and acceptance evidence. Planning is distinct from execution: a generated plan or model proposal does not grant a tool permission and does not bypass policy or owner approval.

Workflow execution is limited to registered, typed handlers and configured permissions. The agent framework is not unrestricted computer control or guaranteed autonomous completion.

### Models and provider routing
- Typed provider interface and model registry.
- Deterministic stub provider for tests and environments without an inference model.
- Optional local Ollama adapter, disabled by default.
- Optional remote Kimi adapter, disabled by default and explicitly invoked.
- Model metadata and capability selection endpoints.
- Bounded request/response handling, sanitized errors and explicit provider configuration.
- No silent local-to-cloud fallback.

The documented Kimi integration currently describes bounded single-turn text and one-image analysis. Full 1M-token context, video input, preserved multi-turn reasoning and tool execution are not claimed as implemented capabilities. No model is downloaded or launched automatically.

### Memory, knowledge and research
The codebase includes separate modules and API routes for:
- Private memory storage and validation.
- Memory lifecycle/dreaming processes.
- Knowledge records and evaluation.
- Research discovery and repository-backed research state.
- Project registry and platform capability catalogue.

These modules are subject to configured database, authentication and policy boundaries. Their existence does not imply synchronization with every ecosystem product or continuous external monitoring.

### Tools, integrations and developer assistance
- Registered tool catalogue and built-in tool adapters.
- Capability registry and metadata evaluation.
- MCP service entry point as an optional integration.
- GitHub metadata/discovery integration.
- Telegram pairing and integration routes.
- Website Gateway integration.
- Device pairing/task contracts.
- NEXUS-related static analysis and patch-proposal modules.

Tool access must remain explicit, least-privileged and auditable. A tool appearing in the registry does not mean its external credentials are configured or that it is authorized for every task.

### Content, media and video intelligence
The authenticated content workflow includes:
- Owner-scoped text drafts, revisions, approval, scheduling and audit records.
- Local-only AI text-draft generation from an owner brief for posts, long-form articles/news, captions, scripts and video briefs. Generated output remains unapproved and unpublished until owner review.
- Telegram transport exclusively through DANIK; the current handoff is text-only and remains disabled until production secrets, edge rate limits and live acceptance are complete.
- Instagram Graph API publishing adapters that still require owner credentials, scopes, public media hosting and a controlled real-account acceptance test.
- Video analysis, storyboard and timeline planning, plus bounded FFmpeg rendering of owner-provided source footage.

KHERADVAR does not train a large image/video model. AI image and prompt-to-video generation require a separately configured external provider; no image-generation provider or video-generation adapter is registered by default. A storyboard, prompt or render job is not proof that source footage was generated.

The repository includes content campaign/scheduling modules, media storage abstractions and a video-intelligence subsystem with components for:
- Video metadata and frame extraction/analysis.
- Scene detection and visual analysis.
- Prompt generation from analysis.
- Typed edit specifications and timeline drafts.
- Generation/render job records and worker paths.
- Output routing and bounded rendering preflight.

Actual generation or rendering depends on configured provider/runtime, available system resources, worker process and output storage. A pipeline or API route does not guarantee an external model provider is connected or that every video format can be processed.

### Defensive security and diagnostics
- Policy evaluation and tool-permission boundaries.
- Owner approval flow for sensitive actions.
- Audit logging and sanitized errors.
- Hardware/resource diagnostics.
- Defensive security-lab modules.
- Database backup/operations helpers.
- Trust/provenance and source-inventory utilities.

Diagnostics are local reports unless a separate integration is deliberately configured. They are not continuous remote monitoring.

## Technology stack

| Layer | Technology |
|---|---|
| Runtime | Python 3.11+ |
| API | FastAPI |
| Validation/configuration | Pydantic and pydantic-settings |
| Persistence | SQLite-first repository |
| Worker | Separate pull-driven Python worker |
| Encryption | Python cryptography package |
| Web UI | HTML, CSS and JavaScript served by the application |
| Optional model runtime | Ollama |
| Optional remote model | Kimi adapter |
| Optional integration protocol | MCP |
| Tests | pytest, pytest-cov |
| Static checks | Ruff, Bandit, pip-audit |

Exact dependency ranges are maintained in pyproject.toml.

## Quick start — Windows local-first mode

Python 3.11 or newer is required.

From PowerShell in the repository root:

    Set-ExecutionPolicy -Scope Process Bypass
    .\scripts\start-local.ps1

The documented local launcher starts the API and its separate pull-driven worker, creates/preserves the workflow encryption key and checks readiness.

Open:
- Operator UI: http://127.0.0.1:8000/ui/
- API documentation: http://127.0.0.1:8000/docs

Stop the local processes with:

    .\scripts\stop-local.ps1

### Manual development setup

    py -3.11 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install --upgrade pip
    python -m pip install -e ".[dev]"
    uvicorn mrhub.main:app --host 127.0.0.1 --port 8000

In a separate terminal, start the worker when queued jobs need processing:

    python -m mrhub.worker_service

The API and worker must use the same persistent MRH_WORKFLOW_PAYLOAD_KEY when encrypted workflow payloads are enabled. Back up the database and its encryption key together; losing the key can make encrypted queued payloads unrecoverable.

## Initial owner setup and authentication

For a fresh local database:
1. Start the application on the local machine.
2. Initialize the owner account through POST /auth/setup with a unique password meeting the documented minimum length.
3. Sign in through POST /auth/login.
4. Send the returned bearer token in the Authorization header for protected endpoints.
5. Revoke the session with POST /auth/logout when finished.

The setup endpoint is loopback-restricted and becomes unavailable after owner initialization. Do not expose the setup route publicly. The in-process login throttle is designed for the documented single-process local runtime; multi-worker deployment requires a shared limiter and correctly configured trusted-proxy handling.

## Model configuration

The deterministic stub provider is available for tests and environments without a configured model.

### Optional local Ollama
Local inference is disabled by default. To opt in, install Ollama and a model separately, then configure:

    MRH_LOCAL_INFERENCE_ENABLED=true
    MRH_LOCAL_INFERENCE_MODEL=<installed-model-name>
    MRH_LOCAL_INFERENCE_BASE_URL=http://127.0.0.1:11434

The adapter is restricted to loopback HTTP, disables redirects and environment proxies, applies finite timeouts and bounds output. A failed local request does not silently fall back to a cloud provider.

### Optional Kimi provider
The Kimi adapter is a separate remote integration and is disabled by default. It requires explicit configuration and invocation. Do not assume credentials, quota, model availability or every advertised model capability are present.

Never place provider keys in source files, logs, issue reports or ordinary chat messages.

## Optional deployment profile

The repository includes a Render blueprint in render.yaml. It intentionally specifies a paid Starter service and a persistent disk because the current SQLite-first runtime needs durable storage.
- This blueprint is not the zero-cost local operating mode.
- Automatic deployment is disabled in the blueprint.
- Do not replace the persistent disk with ephemeral storage.
- Do not move the SQLite database to /tmp.
- Do not expose the local API directly to the public internet.
- Before hosted deployment, review owner bootstrap, trusted proxy handling, secrets, persistent storage, worker readiness and backup/restore.

The presence of render.yaml is deployment configuration, not proof that a live production service currently exists.

## Zero-cost local operating mode

The supported zero-monthly-cost mode is to run the API and worker on an owned computer.
- Keep SQLite data, encryption keys, media and backups on local durable storage.
- Keep paid providers disabled.
- Use Ollama only when a suitable local model is installed and explicitly enabled.
- Use the deterministic stub when no inference model is configured.
- Treat free-tier external services as optional and subject to changing quotas/terms.
- Keep public presentation/edge services separate from the authoritative private database and secrets.

The local mode is not a 24/7 public service; availability depends on the host being powered on and the local runtime being active.

## Tests and engineering checks

Install development dependencies:

    python -m pip install -e ".[dev]"

Run the full test suite:

    pytest

Run static checks:

    ruff check backend tests
    bandit -r backend/mrhub
    pip-audit

Some optional checks require their corresponding tools or integrations. Passing unit tests do not prove that a live provider, external account, device, hosted worker or production database is connected.

CI workflows are maintained in .github/workflows/ and include backend CI, security checks, Scorecard, provenance and selected integration/build validation.

## Repository structure

    backend/mrhub/
      api/                  FastAPI application and route modules
      agents/               GPI/AWI planning, work orders and workflow coordination
      jobs/                 task/job lifecycle, leases, retries and worker support
      security/              authentication, policy, approvals and audit
      providers/             stub, Ollama, Kimi and provider routing
      memory/                private memory repository and lifecycle
      knowledge/             knowledge records and evaluation
      tools/                 built-in tools and registry
      devices/               device pairing and task contracts
      integrations/          GitHub, Telegram, website and code-engine adapters
      content/               campaigns, dispatch and scheduling
      video_intelligence/    analysis, scene, timeline, generation and rendering
      web/                   local operator UI assets
    backend/tests/           backend API, policy, agent and video tests
    cloudflare/              optional edge/integration assets
    contracts/               versioned cross-project contracts
    docs/                    architecture, governance, operations and security
    scripts/                 local and deployment helpers
    tests/                   repository-level validation

## Security and data handling
- Default to local-first operation and loopback binding.
- Use authenticated sessions for protected routes.
- Keep workflow encryption keys stable and private.
- Require explicit policy/approval for sensitive or consequential operations.
- Treat model-generated plans and tool arguments as untrusted input.
- Validate typed contracts, task state transitions and worker leases.
- Keep public data, private memory, device-local state and external provider payloads separated.
- Use bounded timeouts, retries, output sizes and resource limits.
- Do not add arbitrary shell execution as a shortcut for missing integrations.

See docs/OPERATIONAL_CAPABILITIES.md, docs/PROJECT_GOALS_ECOSYSTEM.md and the governance, architecture and security documentation for detailed contracts.

## Current status and acceptance boundaries

The repository contains a substantial local-first API, UI, persistence, task/job lifecycle, planning, provider, memory, integration and video-intelligence implementation with automated tests.

The following must be verified independently before being called production-ready:
- A live hosted deployment and its current source revision.
- Persistent-disk and database backup/restore acceptance.
- Worker/API coordination under the actual deployment environment.
- Live Ollama/Kimi provider calls with owner-configured settings.
- Real Telegram, website and device pairing/authorization flows.
- End-to-end approval, revocation, expiry and recovery behavior against connected products.
- Actual media/video generation and rendering with intended providers and hardware.

The most reliable current status is the exact source branch, CI run and dated release evidence—not an undated statement in a README or roadmap.

## Attribution and license

Original project and author attribution: MR_SIAVASH_IR_BOT. Preserve attribution when redistributing modified copies. See COPYRIGHT.md and CITATION.cff. Do not assume third-party dependencies, model weights, fonts or media assets share the same license as this repository.
