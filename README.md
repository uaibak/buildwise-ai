# BuildWise AI

AI-powered construction planning, estimation, and BOQ platform with a dual AI provider architecture (**BYOAI** + **BuildWise-Managed AI**) and a deterministic construction calculation engine.

**Status: All 4 roadmap phases + normal-user mobile app complete** — dual-provider AI infrastructure (BYOAI + Managed AI), shared deterministic Pakistani construction intelligence, Redis-backed rate limiting/confirmations/health monitoring, an accessible Next.js web dashboard with Playwright E2E tests, and a Flutter mobile app for normal users (homeowners, contractors, estimators).

## Architecture

Modular monolith (`backend/app/`) with strict domain separation:

| Module | Responsibility |
| --- | --- |
| `core/` | Config, AES-256-GCM envelope encryption + KMS abstraction, masking, redacting JSON logs, SSRF-guarded HTTP, errors, enums, JWT/Argon2 |
| `db/` | SQLAlchemy 2.0 async models, session factory, Alembic migrations, audit log |
| `users/`, `organizations/`, `projects/`, `catalogue/`, `estimation/` | Domain models, tenant/RBAC foundations, and versioned construction services (`config`, `units`, `engine`, `services`, `tools`) |
| `ai_adapters/` | `BaseProviderAdapter`, OpenAI-compatible, Anthropic, Gemini adapters, provider registry, normalized internal models |
| `ai_orchestrator/` | Single pipeline for both modes: preferences, mode resolution, capability validation, task model routing, versioned prompts, one-shot structured repair, usage/audit recording |
| `ai_tools/` | Allowlisted tool registry, Pydantic input validation, HMAC-signed Redis-backed confirmation gate |
| `ai_usage/` | Usage records, managed plans/quotas, cost attribution, circuit-breaker health monitoring |
| `core/cache.py`, `core/rate_limit.py` | Redis/in-memory key-value store with atomic Lua scripts, fixed-window rate limiting |
| `api/v1/` | Versioned REST endpoints, consistent envelope, auth/RBAC dependencies |

Non-negotiable rules enforced in code and tests:
- One orchestration pipeline and one shared domain for both AI modes.
- LLMs never compute authoritative financial figures; Phase 1 prompts explicitly forbid it and every response carries `PRELIMINARY` classification plus the "not certified engineering assessments" disclaimer.
- No automatic AI billing-mode switching: `resolve_ai_mode` requires explicit consent, BYOAI failures return errors, and Managed quota exhaustion never reads a saved BYOAI key.
- Credentials encrypted at rest with tenant- and connection-bound AAD (`bw1:<key_id>:<wrapped_dek>:<nonce>:<ciphertext>`), never returned to clients or written to logs, and masked hints only.
- Custom endpoint SSRF protection: HTTPS required in production, DNS resolution validated on every connect, IP pinned at the socket layer (anti-rebinding), redirects disabled by default, loopback/private/metadata blocked unless explicitly approved local endpoints are enabled.
- Consumer chat subscriptions (ChatGPT Plus, Claude Pro, Gemini Advanced) do **not** grant third-party API access. Only official API keys or compatible endpoints are supported.

## Local Setup (macOS / Python 3.11)

```bash
cd "/Users/uaibak/Work Stuff/buildwise-ai"
python3.11 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
cp .env.example .env
# Set BUILDWISE_ENCRYPTION_KEY (32-byte urlsafe base64) and BUILDWISE_JWT_SECRET in .env
.venv/bin/python -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

Start PostgreSQL and Redis (or use Docker Compose):

```bash
docker compose up -d postgres redis
cd backend
../.venv/bin/python -m alembic upgrade head
../.venv/bin/uvicorn app.main:app --reload
```

API docs: `http://localhost:8000/docs`, health: `http://localhost:8000/health`.

Start the frontend (Next.js proxies `/api/v1/*` to `BACKEND_ORIGIN`, default `http://127.0.0.1:8000`):

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

Frontend: `http://127.0.0.1:3000` — screens for onboarding, provider configuration, AI settings, managed usage, streaming construction assistant, and admin dashboard. Sign in with an organization user via `POST /api/v1/auth/token` (token is held in `sessionStorage`; provider API keys never reach browser code).

### Mobile app (for normal users)

`mobile/` is a Flutter app focused on homeowners, contractors, and estimators — **no provider keys, admin tools, or technical settings**. Bottom nav: Home, Ask AI, Estimate, Usage, Materials. Features: `flutter_secure_storage` JWT (with `sessionStorage` for web preview), SSE streaming assistant with `PRELIMINARY` badge and disclaimer, confirmation sheets for state-changing BOQ operations, normal-user project creation (`GET|POST /api/v1/projects`), and plain-language recovery messages with no automatic billing-mode switch.

```bash
cd mobile
flutter pub get
flutter run --dart-define=API_BASE_URL=http://127.0.0.1:8000
flutter analyze && flutter test
```

Platform notes:
- **VS Code**: `mobile/.vscode/launch.json` provides two F5 configs — a native phone-sized macOS preview window (430×932) and a config for any connected iOS/Android device or emulator. Run the backend first.
- **macOS phone preview**: `flutter run -d macos` opens a native (non-browser) phone-sized window. `macos/Runner/DebugProfile.entitlements` + `Info.plist` allow local HTTP networking; iOS deployment target is pinned to 15.0 (`ios/Podfile` post-install) and macOS to 12.0 (`macos/Podfile` post-install) for modern Xcode compatibility.
- **Web preview**: `flutter run -d chrome --web-port=3001` renders the same Flutter UI in Chrome.
- **Android emulator**: `http://10.0.2.2:8000`; **physical device**: your machine's LAN IP.

Local dev sign-in account (seeded for QA): `smoke@example.com` / `SmokePass123!`.

### Environment Variables

| Variable | Purpose |
| --- | --- |
| `BUILDWISE_ENV` | `development` \| `testing` \| `production`; production enforces encryption key, strong JWT secret, no debug, no HTTP |
| `DATABASE_URL` / `DATABASE_SYNC_URL` | Async SQLAlchemy URL and sync Alembic URL |
| `REDIS_URL`, `BUILDWISE_REDIS_PREFIX` | Redis for rate limiting, confirmations, circuit state; graceful in-memory fallback if unavailable |
| `AI_RATE_LIMIT_ENABLED`, `AI_RATE_LIMIT_REQUESTS_PER_MINUTE`, `AI_RATE_LIMIT_BURST` | Per-tenant/user rate limiting (default 30 req/min) |
| `AI_CONFIRMATION_TTL_SECONDS`, `AI_HEALTH_FAILURE_THRESHOLD`, `AI_HEALTH_COOLDOWN_SECONDS`, `AI_QUOTA_RESERVATION_ENABLED` | Confirmation TTL, circuit breaker threshold/cooldown, conservative pre-call Managed AI quota reservation |
| `BUILDWISE_ENCRYPTION_KEY` / `_KEY_ID` | Base64 32-byte master key for DEK wrapping; dev without it uses an ephemeral process-local key |
| `BUILDWISE_KMS_PROVIDER` | `local` or `external` (inject `ExternalKmsKeyProvider` with a KMS client) |
| `BUILDWISE_JWT_SECRET` / `_ALGORITHM` / `_EXPIRE_MINUTES` | Access token signing |
| `BUILDWISE_ALLOW_INSECURE_HTTP` | Dev-only permission for plain HTTP endpoints |
| `BUILDWISE_ALLOW_LOCAL_AI_ENDPOINTS` / `BUILDWISE_APPROVED_LOCAL_ENDPOINTS` | Explicit allowlist (host:port) for local Ollama / LM Studio |
| `AI_HTTP_TIMEOUT_SECONDS`, `AI_MAX_RETRIES`, `AI_MAX_PROMPT_CHARS` | Provider timeout, controlled retry and prompt privacy limits |
| `BUILDWISE_MANAGED_OPENAI_API_KEY`, `_ANTHROPIC_API_KEY`, `_GEMINI_API_KEY` | Server-side BuildWise-managed provider credentials (never exposed) |
| `LOG_LEVEL` | Structured JSON logging level; automatic secret redaction always on |

## API Overview (`/api/v1`)

Envelope: `{"data": ..., "meta": {"request_id": "..."}, "error": null | {code, message, recovery_action, details}}`.

- Auth: `POST /auth/token`
- AI preferences: `GET|PATCH /ai/preferences`
- Provider connections: `GET|POST /ai/providers`, `PATCH|DELETE /ai/providers/{id}`, `POST /ai/providers/{id}/test`, `POST /ai/providers/{id}/rotate-key`
- Models: `GET /ai/models`, `GET /ai/models/{model_id}/capabilities`
- Requests: `POST /ai/requests`, `POST /ai/requests/stream`
- Conversations: `GET /ai/conversations`, `GET /ai/conversations/{id}/messages`
- Usage/quota: `GET /ai/usage`, `GET /ai/managed/quota`
- Admin: `GET|PATCH /admin/ai/providers`, `POST /admin/ai/models/{id}/disable`, `GET /admin/ai/usage`, `GET /admin/ai/usage/summary`, `GET /admin/ai/quotas`, `GET /admin/ai/health`, `POST /admin/ai/models/{id}/health-check`, `POST /admin/ai/models/{id}/enable`
- Projects: `GET|POST /projects` (tenant-scoped, `PROJECT_WRITE` required to create)
- Construction (Phase 2): `GET /construction/tools`, `POST /construction/tools/{tool_name}`, `GET /construction/catalogue`, `GET|POST /construction/prices`, `GET /construction/projects/{id}/specifications`, `GET /construction/projects/{id}/boqs`, `GET /construction/projects/{id}/calculations`

## Tests

```bash
cd backend
../.venv/bin/python -m pytest -q app/tests
../.venv/bin/python -m ruff check app --select F,E9
../.venv/bin/python -m alembic check
```

Frontend checks:

```bash
cd frontend
npm run typecheck
npm run build
npm run test:e2e
```

Mobile checks:

```bash
cd mobile
flutter analyze
flutter test
```

Coverage (73 backend + 6 Playwright E2E + 6 Flutter unit/widget tests) includes unit (encryption, masking, redaction, mode resolution, quotas, capabilities, error normalization, unit conversions, deterministic quantity/BOQ/scenario/quotation calculations, specification versioning, pricing freshness, rate limiting, confirmation signatures, circuit breaker, cost projection), provider contract (same interface tests across OpenAI-compatible, Anthropic, Gemini), security (credential leakage, tenant isolation, SSRF, tool allowlist/confirmation, no silent mode switching, RBAC, confirmation gates, no fabricated prices, AI-outage calculator availability, rate limit 429/Retry-After, circuit-open blocking, quota reservation), integration (live Redis atomic operations), and regression (provider/mode independence and identical deterministic BOQ outputs under BYOAI vs Managed AI; secret-free records).

## Phase 2 Details & Limitations

- **Shared engine**: `app/estimation/config.py` + `engine.py` versioned Pakistani conventions (`ENGINE_VERSION=bw-engine-pk-2.0.0`, `FORMULA_VERSION=pk-residential-2026.1`, `UNIT_REGISTRY_VERSION=units-pk-2026.1`): sq ft, sq m, sq yd, marla (272.25 sq ft), kanal (5445 sq ft); pure `Decimal` arithmetic with ROUND_HALF_UP; economy/standard/premium coefficients; labour trade split, equipment schedule, overhead/profit/contingency/GST rates; LOW/BASE/HIGH scenarios; deterministic quotation IDs.
- **Pricing integrity**: Only `FRESH` verified regional price records (matching currency, within `MAX_PRICE_AGE_DAYS=90`, confidence >= `MIN_PRICE_CONFIDENCE=0.5`) enter authoritative material totals. Missing/stale/wrong-currency prices are excluded and explicitly reported in `pricing_complete`, `unavailable_items`, and `stale_items`; no fabrication or interpolation. Labour/equipment figures come from versioned planning schedules clearly labeled as assumptions, not live market quotes. Every BOQ and quotation carries `PRELIMINARY` classification and the non-certified disclaimer.
- **Allowlisted tools (8)**: `get_project_details`, `get_material_catalogue`, `search_regional_prices`, `calculate_construction_quantities`, `generate_boq`, `compare_materials`, `calculate_budget_scenarios`, `generate_quotation`. Direct deterministic tool calls work even when all AI providers are unavailable. State-changing tools (`generate_boq`, `generate_quotation`) require explicit user confirmation (single-use, argument-bound token); AI-orchestrated tool calls surface a confirmation card and only execute after resubmission with `confirm_tools: true` and `confirmation_id`.

## Phase 3 Details & Limitations

- **Redis-backed coordination**: `core/cache.py` implements a shared `KeyValueStore` with `RedisStore` (Lua scripts for atomic compare-and-pop and fixed-window INCR/EXPIRE) and `InMemoryStore` fallback when Redis is unavailable. `RateLimiter` enforces 30 req/min per org+user on `/ai/requests` and `/ai/requests/stream` (429 + `Retry-After`).
- **Confirmations**: `ConfirmationService` now issues HMAC-signed, single-use tokens with shared-store persistence (default 300s TTL), so confirmations survive restarts and work across workers; forged, expired, cross-tenant, cross-user, or argument-tampered tokens are rejected without consuming the valid token.
- **Health & circuit breaker**: `ProviderHealthMonitor` tracks per-model `CLOSED`/`OPEN`/`HALF_OPEN` circuit state in Redis plus `ai_models` health columns, records every transition in `ai_provider_health_events`, and integrates with orchestrator retries/streaming (threshold default 3, cooldown 300s). Admin endpoints expose `GET /admin/ai/health`, `POST /admin/ai/models/{id}/health-check`, `POST /admin/ai/models/{id}/enable`, `GET /admin/ai/usage/summary`, and `GET /admin/ai/quotas`.
- **Managed quota & cost**: conservative pre-call cost/token projection prevents exhausted credits from reaching a provider (never falls back to BYOAI); post-call debit uses a period-filtered, row-locked quota update and records usage with fallback model pricing.

## Phase 4 Details & Limitations

- **Frontend (`frontend/`)**: Next.js 15 App Router + React 19 + TypeScript + Tailwind CSS v4. Pages: `/` (onboarding with explicit Managed vs BYOAI billing/credential explanation and consumer-subscription warning), `/providers` (provider/endpoint config, test, rotate, delete, masked hints only), `/settings` (mode/model/connection, explicit mode-switch confirmation), `/usage` (credits, progress, quotas, per-task history), `/assistant` (SSE streaming with active mode/provider indicator, `PRELIMINARY` badge + disclaimer, confirmation cards, deterministic tool panel), `/admin` (health/circuit state, health-check, enable/disable, usage summary, quotas). Auth token in `sessionStorage`; no provider key ever reaches browser code.
- **E2E (`frontend/e2e/`)**: Playwright Chromium suite (6 tests) covering onboarding copy, provider key handling/masked hint, mode-switch confirmation, streaming + classification + deterministic tool, quota-exhaustion recovery without mode switch, and admin dashboard. `npm run typecheck`, `npm run build`, `npm run test:e2e` all pass.
- **Streaming tools**: `StreamEvent` now supports `confirmation` and `tool_result` events so streamed tool calls enforce the same confirmation gate as non-streaming requests.
- **Mobile details (`mobile/`)**: Flutter app targeting iOS, Android, macOS (phone-sized preview), and web (browser preview). `TokenStorage` uses `flutter_secure_storage` on native and `sessionStorage` on web. All screens use the same `/api/v1` backend and share the same deterministic construction engine; no credentials or admin controls are present. VS Code F5 launch configs live in `mobile/.vscode/launch.json`. `flutter analyze` and `flutter test` (6 tests) pass.
- **Remaining / production notes**: external KMS requires injecting a real KMS client. No real market price data is bundled; populate `regional_price_records` with sourced, dated observations before relying on material totals. Production deployment needs TLS, a real KMS, hardened JWT secret management, and device/emulator testing on iOS/Android (the current environment lacks `Simulator.app` and Android AVDs, so QA used the native macOS phone preview and Chrome web preview).

## Git

`.env`, generated build artifacts, and `screenshots/` are ignored (`.gitignore`). The initial commit contains the full Phase 1–4 + mobile implementation; follow-up commits add the README, VS Code launch configs, macOS keychain fix, and dev CORS support for the browser preview (`BUILDWISE_CORS_ORIGINS`). Push with `git push -u origin main`.
