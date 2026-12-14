# Smart HTTP Requester

Submit one HTTP request or a batch, then poll for results. FastAPI authenticates users and validates destinations. PostgreSQL stores the tasks and an outbox. A Python relay publishes committed events to RabbitMQ. Go and Rust compete for the same deliveries and save the outcome in PostgreSQL.

**A successful submission returns `202 Accepted`.** The task and its outbox event have committed. The request to the destination may still be waiting for a worker or for RabbitMQ to recover.

## Run locally with Compose

Use a recent Docker Compose v2 with support for `configs.content` (2.23.1 or later). In the combined package, keep `requester-api`, `worker-go` and `worker-rust` side by side. Run all commands below from `requester-api`.

```sh
python docker/init_env.py
docker compose --profile workers --profile monitoring up -d --build
docker compose --profile workers --profile monitoring ps
docker compose logs -f outbox api
```

The first command creates `.env` with random local passwords and refuses to overwrite an existing file. On Windows, `py docker/init_env.py` also works. The connections in this development stack use plain TCP. Use TLS and secure secret delivery in other environments. The Go connection strings and Rust settings in Compose assume URL-safe, YAML-safe credentials like the generated hex strings.

- [Interactive API docs](http://127.0.0.1:8000/docs) and [OpenAPI](http://127.0.0.1:8000/api/openapi.json)
- [Prometheus](http://127.0.0.1:9090) and [Grafana](http://127.0.0.1:3000) with user `admin` and `GRAFANA_PASSWORD`
- [API metrics](http://127.0.0.1:8000/v1/metrics) and [metric definitions](PROMETHEUS_METRICS.md)

For the API-only package, `docker compose up -d --build` starts PostgreSQL, Redis, RabbitMQ, the API and the relay. Until a worker consumes messages, tasks stay pending. To connect the worker repositories, configure `GO_WORKER_DIR` and `RUST_WORKER_DIR` in `.env` and enable the `workers` profile. Use `docker compose up -d --build worker-go` to run just that worker and its dependencies alongside an already running API.

### Submit a task

The JSON login and registration endpoints accept a 64-character hexadecimal SHA-256 digest. Anyone with this digest can log in. Protect it like a password. The Swagger UI password form at `/v1/auth/token` accepts a plain password and computes the digest on the server.

This example uses Bash, curl, jq and sha256sum. Choose a new username on the first run. For an existing account, skip registration. Replace the example destination with a public endpoint you control if required.

```bash
base=http://127.0.0.1:8000/v1
read -rsp 'Demo password: ' password
echo
digest=$(printf %s "$password" | sha256sum | cut -d ' ' -f1)
unset password
payload=$(jq -nc --arg h "$digest" '{username:"first-demo",password_hash:$h}')
curl -fsS "$base/auth/register" --json "$payload"
token=$(curl -fsS "$base/auth/login" --json "$payload" | jq -er .access_token)
unset digest payload
auth="Authorization: Bearer $token"
task=$(curl -fsS "$base/requests/" -H "$auth" \
  --json '{"url":"https://example.org/","method":"GET","max_attempts":2}')
echo "$task" | jq '{id,status,attempt_count}'
id=$(echo "$task" | jq -er .id)
curl -fsS "$base/requests/$id" -H "$auth" | jq
```

For a batch, send a JSON array to `POST /v1/requests/batch`. All rows commit together and the response follows input order. Polling and cancellation use the same IDs for both submission modes.

| Route under `/v1` | Behavior |
| --- | --- |
| `POST /auth/register`, `POST /auth/login` | Register a username or obtain an opaque bearer token. Duplicate registration returns 409. |
| `GET /auth/me`, `POST /auth/refresh`, `POST /auth/logout` | Inspect, rotate or revoke the current token. One token per user, valid for seven days. Logging in after expiry creates a fresh token. |
| `POST /requests/`, `POST /requests/batch` | Accept one task or 1–50 tasks. A batch counts as one API request for rate limiting. |
| `GET /requests/?skip=0&limit=20` | List your tasks, ordered by latest update and UUID. Maximum page size is 100. |
| `GET /requests/{task_id}` | Read the status and stored result without resolving DNS. |
| `PUT /requests/{task_id}` | Replace URL, method, headers and body while pending. Omitted fields take their defaults. The attempt budget stays unchanged. |
| `DELETE /requests/{task_id}` | Change a pending task to `canceled`. The record remains visible. |

A non-pending edit returns 400, an invalid token 401, a different owner's task 403 and a missing task 404. The request body limit is 1 MiB (413). Invalid input returns 422, throttling 429 and temporary DNS, database or Redis failures can return 503. If the connection breaks during commit, check the task list before resubmitting. Two separate creation requests can create two tasks.

## Delivery and recovery

1. The domain service validates all distinct destinations before opening the write transaction. An `AFTER INSERT` trigger inserts an outbox row for each new pending task. Rollback removes both.
2. The relay claims up to 16 due events with `FOR UPDATE SKIP LOCKED` and a 30-second lease. It releases the database locks before publishing. The message is persistent, uses mandatory routing and requires a publisher confirm. A late confirm can settle only the matching event ID and lease token.
3. After a confirmed publish the relay deletes the event. A worker claim can also remove that event. A failed publish keeps the event for a later attempt. A crash between confirmation and deletion can duplicate the message.
4. Either worker can claim `pending → running` when `attempt_count` matches the delivery and is below `max_attempts`. Claiming increments the counter. Finishing checks `running` and that attempt number. The worker stores `done` with `{"result":"..."}`, `failed` with `{"error":"..."}`, or `pending` for a retry.
5. The workers normally send retries through the TTL queues. The transition back to `pending` creates a backup event due after the normal delay plus 60 seconds. Claiming the next attempt removes the backup. A healthy idle relay also checks every ten seconds for `running` tasks older than 90 seconds. It schedules eligible GET, PUT and DELETE attempts or marks the outcome unknown and sends a failure event. Workers also handle redelivery after 60 seconds.

The contract gives **at-least-once publication**. PostgreSQL cannot make an external HTTP side effect atomic with a local commit. The workers avoid automatic POST and PATCH retries. When the destination supports idempotency, send a stable `Idempotency-Key` in the task headers. Monitor disk space and outbox growth during outages. Loss of the broker's storage after a confirmed publish requires reconciliation.

| Purpose | Exchange | Routing key | Queue |
| --- | --- | --- | --- |
| New task | `tasks.exchange` | `tasks.queue` | `tasks.queue` |
| Delayed retry | `tasks.dlx` | `tasks.retry.{n}s` | `tasks.retry.{n}s` |
| Expired retry | `tasks.dlx` | `tasks.queue` | `tasks.queue` |
| Terminal failure | `tasks.dlx` | `failed` | `tasks.dlq` |

A first delivery contains `{"task_id":"<uuid>"}`. Retries also include `expected_count`, the number of attempts already started. Delays are 1, 2, 4, 8, 16, 32 and 64 seconds, capped at 64. The legacy `retry.1s` binding remains an alias. Messages carry no target credentials or request bodies.

## Run the Python processes directly

Use CPython 3.14 and uv. Supply external PostgreSQL, Redis and RabbitMQ endpoints using [the environment template](.env.example). Compose keeps these service ports private. Set real credentials for your services. Apply all SQL files in lexical order to an empty database using `psql` with the appropriate `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` and a password source.

```sh
uv sync --locked --all-groups --python 3.14
for f in migrations/*.sql; do
  psql -v ON_ERROR_STOP=1 -f "$f" || exit 1
done
uv run --no-sync uvicorn application:app --no-access-log
```

The default `OUTBOX_MODE=embedded` starts one asyncio task in each ASGI process during FastAPI lifespan. Keep lifespan enabled. For independent scaling, set `OUTBOX_MODE=external` for the API and start the relay separately. Compose already does this.

```sh
# Terminal 1
export OUTBOX_MODE=external
export PROMETHEUS_MULTIPROC_DIR="$(mktemp -d)"
uv run --no-sync granian --interface asgi --workers 2 --no-access-log application:app

# Terminal 2
uv run --no-sync python -m outbox
```

Start the relay before the consumers so it can declare the topology. A blocked server runner returns only after shutdown. Starting the relay after that call would leave it idle while the API serves requests.

## Upgrade an existing database

1. Back up PostgreSQL and the broker configuration. Stop submissions, drain existing deliveries and retries, then stop the old workers and publishers. Confirm that you are connected to the intended database. The container init directory runs only when creating an empty data directory.
2. Review `SELECT status, count(*) FROM tasks GROUP BY status`, invalid limits, exhausted tasks and duplicate non-null `tokens.access_token` values. Existing `pending` and `BEFORE RMQ` rows with invalid low limits or at least 20 attempts become failed. Other out-of-range limits are clamped to 1–20. Resolve duplicate tokens before creating the unique index.
3. For a database already at 0004, run the two commands below in order during a maintenance window. Index creation can block writes. Skip migrations already applied.
4. Review old `pending`, `running` and `BEFORE RMQ` rows **before launching the new relay**. The migration does not enqueue historical rows. The live recovery scan does act on stale running tasks. Legacy `BEFORE RMQ` is displayed as `needs_review`. Check the recipient and queue before deciding whether to recreate an old request, especially a POST or PATCH.
5. Preserve existing database and broker credentials and the original broker node identity when reusing volumes. Changing default environment values does not rotate existing users. Check existing queue arguments. If incompatible, use a clean vhost or drain and migrate the queues before starting consumers. Legacy retries lacking `expected_count` require review in the DLQ. Start the new relay, updated workers and API together.

```sh
psql -v ON_ERROR_STOP=1 -f migrations/0005_sessions_and_task_limits.sql
psql -v ON_ERROR_STOP=1 -f migrations/0006_transactional_outbox.sql
```

## Limits and network policy

- HTTP and HTTPS only. Allowed methods are GET, POST, PUT, PATCH and DELETE. `max_attempts` is an integer from 1 to 20, default 5. The first attempt counts.
- Up to 256 KiB of UTF-8 body text, 32 headers and 16 KiB of headers per task. The API rejects control characters, duplicate header names ignoring case, and transport or forwarding headers such as `Host` and `Content-Length`. Successful worker responses are limited to 4 MiB of UTF-8 text without NUL bytes.
- The API checks literal IPv4 and IPv6 addresses and all DNS A and AAAA answers on creation and replacement. Mixed public and forbidden results fail. DNS lookups share a three-second deadline and allow 16 concurrent host checks per process by default.
- Set `ALLOWED_DOMAINS=["api.example.org"]` for exact, lowercase ASCII or punycode host matching. No suffix wildcards. `ALLOWED_PORTS=[80,443]` is the default. Empty arrays disable the respective allowlist. With no environment file the domain list is empty.
- DNS can change after admission. The bundled workers recheck network destinations, disable redirects and ignore environment proxies. Keep the three copies of `denied_networks.txt` in sync. Apply independent egress controls for internal services, metadata endpoints, local routes and private infrastructure. Restrict incoming access to the API, docs and metrics. Only trust forwarded client addresses from a known proxy.
- `HASH_WORKERS=2` limits concurrent password checks per API process. The Compose default uses Argon2id with 64 MiB per active hash. Existing bcrypt and Argon2 hashes remain verifiable. Redis applies a weighted 60-second limit per client address, default 100. See [data handling](description.md).

## Verification

```sh
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync bandit -q -c pyproject.toml -r . -ll
uv run --no-sync pytest -q
```

Use only a **disposable** migrated database, Redis instance and empty RabbitMQ vhost for the integration suite. Stop all consumers, API servers and relay processes first. Tests change a queue binding, create rows and consume messages. DNS answers are deterministic in both modes. The CI workflow shows the service setup.

```sh
RUN_INTEGRATION=1 RATE_LIMIT=10000 uv run --no-sync pytest -q --cov --cov-report=term-missing
psql -v ON_ERROR_STOP=1 -f scripts/explain.sql
USE_ARGON=true uv run --no-sync python -m scripts.benchmark_hashes
USE_ARGON=false uv run --no-sync python -m scripts.benchmark_hashes
```

The SQL experiment uses temporary tables and rolls back. The Linux benchmark runs four password verifications and reports process RSS and event loop delay. The [architecture decisions](docs/adr/) cover task ownership, messaging, rate limits and metrics.
