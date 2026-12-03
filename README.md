# LandSight backend

Backend for land parcel analysis: geometry validation, legal constraints, natural and infrastructure profiles,
suitability scoring and background workflows. Stores domain logic, DTO/contracts, migrations, API and worker
entrypoints.

## What runs in the full stack

| Service | Purpose | Published port |
| --- | --- | --- |
| `postgres` | PostgreSQL 17 + PostGIS 3.5, all module schemas | `15432` |
| `redis` | Celery broker and result backend (password-protected) | `6379` |
| `minio` | S3-compatible object storage for DEM and climate rasters | `9000` (API), `9001` (console) |
| `minio-init` | One-shot job: creates the `landsight-dem` and `landsight-climate` buckets with public read | — |
| `migrate` | One-shot job: Alembic `upgrade head` for every module in dependency order | — |
| `llama-server` | llama.cpp OpenAI-compatible LLM server for interpretation reports (CUDA) | `8081` |
| `app` | Granian ASGI application | `8000` |
| `worker-analysis` | Celery worker for the analysis pipeline, consumes `analysis,default` | — |
| `worker-interpretation` | Celery worker for interpretation reports, consumes `interpretation,default` | — |
| `beat` | Celery beat scheduler; relays the transactional outbox every 10 seconds | — |

The analysis and interpretation workers are separate on purpose: a long LLM report never blocks the analysis
pipeline. Both also consume the `default` queue, where the outbox relay task lives, so events are dispatched even
when one kind of worker is fully busy.

## Requirements

Docker Compose path:

- Docker Engine with the Compose plugin (`docker compose`), or Podman with `COMPOSE_CMD="podman compose"`.
- NVIDIA driver and NVIDIA Container Toolkit — `llama-server` uses the CUDA image and requests a GPU.
- About 6 GB of free disk space for the default GGUF model.

Local (hybrid) path additionally needs:

- `uv >= 0.9.0` and `just >= 1.45.0`.
- System GDAL 3.8 development packages (the project pins `gdal==3.8.4`).

## Configuration

All settings are read from environment variables (see `.env.example`); the application never reads `.env`
itself, Docker Compose passes it in:

```bash
cp .env.example .env
```

The groups are:

- `DATABASE_*` — PostgreSQL connection (`DATABASE_PORT=15432` matches the published container port).
- `REDIS_*` — Celery broker; `REDIS_PASSWORD` must match the Redis container password.
- `S3_*` — MinIO endpoint, bucket names and credentials (`admin` / `password123` by default).
- `LLM_*` — OpenAI-compatible LLM server, model name and token budget.
- `AUTH_*` — JWT secret and token lifetimes.
- `ANALYSIS_WORKER_CONCURRENCY`, `INTERPRETATION_WORKER_CONCURRENCY` — prefork processes of the workers.

`.env.docker` is merged **after** `.env` inside Docker Compose and only overrides hosts (`postgres`, `redis`,
`minio`, `llama-server`) so containers talk to each other by service name. It contains no secrets and is safe to
commit. Keep your real `.env` out of version control.

> `INTERPRETATION_WORKER_CONCURRENCY` should equal the `--parallel` slots of `llama-server` (2 by default):
> more concurrent report tasks than LLM slots only queue inside the server.

## Full stack with Docker Compose

This is the fastest way to run everything: database, Redis, S3, migrations, API, both workers and the scheduler.

1. Prepare the environment file:
   ```bash
   cp .env.example .env
   ```
2. Download the default GGUF model into `./models` (about 5 GB, one time):
   ```bash
   just model-download
   ```
   To use another model, put the file into `./models`, update the `--model` argument in `docker-compose.yml`
   and set `LLM_MODEL` in `.env` to the same alias.
3. Start the whole stack (builds the image, waits for healthchecks, runs migrations):
   ```bash
   just up
   ```
4. Check that it is alive:
   ```bash
   curl http://127.0.0.1:8000/system/health   # {"status":"ok"}
   ```
5. Useful endpoints:
   - API: `http://127.0.0.1:8000/api/v1/...`
   - OpenAPI UI (Scalar): `http://127.0.0.1:8000/schema/scalar`
   - MinIO console: `http://127.0.0.1:9001` (`admin` / `password123`)
   - llama.cpp server: `http://127.0.0.1:8081/v1`
6. Follow the logs or stop everything:
   ```bash
   just logs
   just down
   ```

Start only the infrastructure when the API and workers run locally:

```bash
just infra-up        # PostgreSQL, Redis, MinIO (+ buckets), llama-server
just infra-up-lite   # PostgreSQL, Redis, MinIO only, no GPU or model required
```

## Local development (API and workers outside Docker)

1. Install dependencies and git hooks:
   ```bash
   just setup
   ```
2. Copy `.env.example` to `.env` (the defaults already point at the published container ports).
3. Start the infrastructure (see above) and apply migrations:
   ```bash
   just migration-upgrade-all
   ```
4. Run each process in its own terminal:
   ```bash
   just app-serve             # API with hot reload on APP_HOST:APP_PORT
   just worker-analysis       # analysis pipeline + outbox relay
   just worker-interpretation # interpretation reports + outbox relay
   just beat                  # scheduler that drains the transactional outbox
   ```

Without a running `llama-server` the rest of the system still works: report generation degrades to the safe
fallback texts built from the evaluation data, and the report is stored as completed.

## Just recipes

| Command | What it does |
| --- | --- |
| `just setup` | Creates `.venv`, installs dependencies and pre-commit hooks |
| `just up` | Full Docker Compose stack (build, wait for health, migrations, API, workers, beat) |
| `just infra-up` | Infrastructure with the LLM server (needs GPU and the GGUF model) |
| `just infra-up-lite` | PostgreSQL, Redis, MinIO only |
| `just llm-up` | Only the llama.cpp server |
| `just model-download` | Downloads the default GGUF model into `./models` |
| `just down` | Stops the stack |
| `just logs` | Follows the compose logs |
| `just app-serve` | Runs the API locally with hot reload |
| `just worker-analysis` | Runs the analysis Celery worker |
| `just worker-interpretation` | Runs the interpretation Celery worker |
| `just beat` | Runs the Celery beat scheduler (outbox relay) |
| `just test` | Runs the test suite |
| `just lint` / `just fmt` / `just check` | Static analysis, formatting, all checks |
| `just migration-*` | Create, apply and inspect per-module migrations |
| `just docs-serve` / `just docs-build` | Documentation preview and build |
| `just changelog-fragment` / `just changelog-build` | Towncrier changelog workflow |

## Migrations

The project keeps one Alembic configuration per module (`platform`, `identity`, `parcel`, `topography`,
`infrastructure`, `climate`, `restriction`, `analysis`, `interpretation`). Migrations must be applied in that
order because later modules reference earlier schemas.

```bash
just migration-upgrade-all              # apply every module
just migration-upgrade analysis         # apply one module
just migration-create analysis "add column"
just migration-downgrade analysis 1
just migration-current analysis
just migration-history analysis
```

Inside Docker Compose the `migrate` service does the same `upgrade head` loop and the API/workers start only
after it succeeds.

## Troubleshooting

- **`llama-server` is unhealthy.** Check that the GPU is visible (`docker run --rm --gpus all nvidia/cuda:12.4.0-base-ubuntu24.04 nvidia-smi`), that `nvidia-container-toolkit` is installed, and that the model file name
  matches the `--model` argument. `docker compose logs llama-server` shows the load errors.
- **Port already in use.** Change the published port in `docker-compose.yml` and the matching value in `.env`
  (`DATABASE_PORT`, `REDIS_PORT`, `APP_PORT`, `S3_ENDPOINT`, `LLM_BASE_URL`).
- **`env file .env not found`.** Docker Compose requires `.env` next to `docker-compose.yml`; copy it from
  `.env.example`.
- **Empty or missing buckets.** `minio-init` creates them once; check `docker compose logs minio-init` and the
  credentials in `S3_*`.
- **Reports are slow or the LLM saturates.** Keep `INTERPRETATION_WORKER_CONCURRENCY` equal to the llama.cpp
  `--parallel` value, or increase both together.
- **New migrations after switching branches.** Run `just migration-upgrade-all`; the `migrate` compose service
  only runs at stack start.

## Contributing

See [Contributing](https://landsight.github.io/backend/contributing) for requirements, setup commands, and
development workflow.
