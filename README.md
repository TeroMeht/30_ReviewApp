# FastAPI + Next.js Template

Project skeleton mirroring the architecture of `26_ReactFastApp`. Copy this
folder, rename, and start building. It runs locally (Windows / WSL) for
development and in Docker on a Linux VM for deployment.

## Layout

```
<project>/
  backend/              # FastAPI + asyncpg + ib-async
    core/               # config (pydantic-settings)
    db/                 # raw asyncpg per-table modules
    routers/            # HTTP layer (FastAPI APIRouters)
    services/           # business logic
    schemas/            # pydantic models
    helpers/            # cross-cutting helpers
    my_logging/         # logging setup
    dependencies.py     # FastAPI Depends() providers
    main.py             # app + lifespan + router includes
    pyproject.toml
    uv.lock             # committed; the Docker build installs exactly this
    Dockerfile
  frontend/             # Next.js (App Router) + Tailwind
    app/                # routes
      (root)/           # shared chrome route group
    components/
      ui/               # primitives (shadcn-style)
    lib/                # api_prefix, utils, types
    generated/          # openapi-typescript output
    constants/
    public/
    package.json
    Dockerfile
  docker-compose.yml    # postgres + backend + frontend
  .env.example          # copy to <env-repo>/<project>.env
```

## Architecture at a glance

```
browser -> Next.js (/api/* rewrite) -> FastAPI router -> service -> db
                                                               \-> ib-async -> IB Gateway
```

- **CORS-free**: the browser only talks to the Next.js origin. Next proxies
  `/api/*` to FastAPI via the rewrite in `next.config.ts`.
- **Relative API prefix**: `frontend/lib/api_prefix.ts` must be `'/api'`,
  never a full `http://host:port/api` URL. A full URL makes the browser call
  the backend directly, which does not exist outside Docker's network.
- **Typed contract**: `npm run gen:types` regenerates `frontend/generated/api.ts`
  from FastAPI's OpenAPI schema.
- **Shared resources**: the asyncpg pool and the `IBSource` are created in the
  FastAPI lifespan and exposed through `Depends()` providers in
  `dependencies.py`.

## Configuration

All settings live in one env file outside the repository, named after the
project: `<env-repo>/<project>.env`. Never commit it.

- Location: `C:/codebase/env-repo` on Windows, `~/codebase/env-repo` on
  Linux/WSL. Override with the `ENV_REPO` environment variable.
- `backend/core/config.py` loads that file if it exists. In Docker the same
  file is passed by compose (`env_file:`), so the variables arrive as real
  environment variables and the file itself is not needed in the container.
- `extra="ignore"` is set, so the same file can also hold `POSTGRES_USER`,
  `POSTGRES_PASSWORD` and `POSTGRES_DB` for the postgres container.
- Setting names are case sensitive.

Required values (see `.env.example`): `DATABASE_URL`, `IB_CLIENT_ID`,
`API_PREFIX`, `ALLOWED_ORIGINS`, plus any app-specific keys. `IB_HOST` and
`IB_PORT` come from `IBSourceConfig` in the `data_sources` package.

### Same file, different hosts

The same env file is used for local development and for Docker, but the
hostnames differ. Values in compose `environment:` override `env_file:`, so
keep the file set up for local development and override only what changes in
the container:

| Setting | Local (backend on host) | In the backend container |
|---|---|---|
| `DATABASE_URL` | `...@127.0.0.1:<host port>/<db>` | `...@postgres:5432/<db>` |
| `IB_HOST` | `127.0.0.1` | IB Gateway container name |
| `IB_PORT` | `4002` (published port) | `4004` (container port) |

## Local development

```bash
# backend
cd backend && uv sync && uv run uvicorn main:app --reload

# frontend (second terminal)
cd frontend && npm install && npm run dev

# with the backend running, refresh the API types
npm run gen:types
```

`npm run dev` also goes through the `/api` rewrite. Without `BACKEND_URL` it
forwards to `http://localhost:8000`.

## Python dependencies from other repositories

`data_sources` and `indicators` are separate repositories. Do not use
`file:///C:/...` paths: they exist only on Windows and get written into
`uv.lock`. Use relative paths in `backend/pyproject.toml`:

```toml
dependencies = [
    "data_sources",
    "indicators",
    # ...
]

[tool.uv.sources]
data_sources = { path = "../../data_sources" }
indicators   = { path = "../../indicators" }
```

This assumes the layout `.../prod/<project>/backend` next to
`.../prod/data_sources` and `.../prod/indicators`, on every machine and
inside the image.

After changing `pyproject.toml` or the packages' own dependencies, regenerate
the lock and commit it:

```bash
cd backend
rm uv.lock && uv lock
grep -n "C:/" uv.lock     # must print nothing
```

A stale lock with Windows paths is the usual reason `uv sync --frozen` fails
in the Docker build.

## Docker deployment

### Files

- `backend/Dockerfile` copies the two packages to `/codebase/prod/<name>` so
  the relative paths resolve, then runs `uv sync --frozen --no-dev` and
  starts uvicorn on `0.0.0.0:8000`.
- `frontend/Dockerfile` is a multi-stage Next.js `standalone` build. The
  rewrite target `BACKEND_URL` is evaluated at build time, so it is a build
  arg.
- `docker-compose.yml` builds the backend with the two package folders as named
  build contexts.


Only the frontend is published, and only on the VM's loopback. The backend has
no `ports:` entry on purpose: it is reachable only from other containers.
`--host 0.0.0.0` in the backend's `CMD` is about the container's own network
interfaces, not about exposure to the internet. Keep the `127.0.0.1:` prefix
on every published port, because Docker-published ports bypass `ufw`.

### Build and run

```bash
cd ~/codebase/prod/<project>
docker compose config > /dev/null && echo valid
docker compose up -d --build
docker compose ps
docker compose logs -f backend
```

### Update workflow on the VM

```bash
git -C ~/codebase/prod/data_sources pull --ff-only
git -C ~/codebase/prod/indicators   pull --ff-only
git -C ~/codebase/prod/<project>    pull --ff-only
cd ~/codebase/prod/<project>
docker compose up -d --build
```

The packages are baked into the image at build time. A `git pull` alone
changes nothing in a running container; rebuild to pick up the change. Rebuild
the frontend whenever `next.config.ts` or `api_prefix.ts` changes, because
both are compiled in.

## IB Gateway

The app talks to Interactive Brokers through an IB Gateway that runs in **its
own container** (for example `ghcr.io/gnzsnz/ib-gateway`), usually as a separate
compose project. The backend reaches it by container name over a shared Docker
network. `data_sources` makes the connection, using `IB_HOST`, `IB_PORT` and
`IB_CLIENT_ID` from the settings.

### 1. Create the shared network and attach the gateway

```bash
docker network create ib-net
docker network connect ib-net <ib-gateway-container-name>
```

`docker network connect` is lost if the gateway container is recreated. To make
it permanent, add this to the gateway's own compose file and run
`docker compose up -d` there (the gateway logs in again, which can trigger a
2FA prompt on a live account, so pick a quiet moment):

```yaml
services:
  ib-gateway:
    networks:
      - default
      - ib-net

networks:
  ib-net:
    external: true
```

The backend side is already in the compose file above (`networks:` on the
backend plus the external `ib-net`). Compose refuses to start with
`network ib-net declared as external, but could not be found` until the
network exists.

### 2. Host and port

Use the container name as `IB_HOST` and the gateway's **internal** port as
`IB_PORT`.

```
127.0.0.1:4002  ->  4004 inside the gateway container
 (published on     (relay port: what other containers use)
  the VM)
```

| Client runs | Host | Port |
|---|---|---|
| Backend container (on `ib-net`) | gateway container name | `4004` paper, `4003` live |
| On the VM, outside Docker | `127.0.0.1` | published port (e.g. `4002`) |
| Your PC through an SSH tunnel | `127.0.0.1` | the local end of the tunnel |

Keep `IB_PORT=4002` in the env file for local use and override it with `4004`
in compose. Never use `127.0.0.1` or `localhost` inside the backend container:
that is the container itself, and the symptom is `[Errno 111] Connection refused`.
The ports differ between images, so check the image's README.

### 3. Client IDs

Every program connected to the same gateway needs its own `IB_CLIENT_ID`. If
the app on your PC and the container share an ID, they kick each other off.
Set a unique value for the container in compose (`IB_CLIENT_ID: "31"`). Do the
same for any other app that uses the same gateway.

### 4. When the connection is opened

`IBSource` (in `data_sources`) only holds host, port, client ID and an
`ib_async.IB` object. Building it opens no socket, and `ib_async` does not
reconnect by itself. The socket is opened by `connect()`, which does nothing
if it is already open.

Recommended design: do not connect in the lifespan. Connect on first use in a
dependency (`get_connected_ib_source` in `dependencies.py`) that checks
`source.ib.isConnected()`, connects under a lock if needed, and returns a 503
with the real reason if the connection fails. Routes that need IB, such as the
"fetch bars" batch, depend on it. The backend then starts cleanly with the
gateway down, and a dropped socket is reopened on the next request.

Notes:

- A background batch should not hang forever on an unanswered IB request. Wrap
  each `reqHistoricalDataAsync` call in `asyncio.wait_for(..., timeout=...)`.
- Run a single uvicorn worker. Each worker would open its own IB connection and
  keep its own in-memory fetch state.
- If you disconnect after each batch, release the socket in a `finally` and
  count overlapping batches so the last one disconnects. The gateway can
  refuse the same client ID for a few seconds after a disconnect, so retry the
  connect.

### 5. Daily restart, login and 2FA

IB restarts the gateway every day, and a full re-login happens about weekly.
Paper accounts do not ask for 2FA; live accounts send an IBKR Mobile prompt.
A second login with the same paper account (TWS, the mobile app) also kicks the
gateway's session. After any of these the API socket is closed, which is why
the app must reconnect on demand rather than only at startup.

Avoid `depends_on: condition: service_healthy` for the gateway in any compose
file: a gateway waiting for 2FA would block the whole stack.

### 6. Viewing the gateway (VNC)

VNC is published on the VM's loopback only. Reach it through an SSH tunnel:

```bash
ssh -L 5901:127.0.0.1:5900 <user>@<vm-ip>
```

Then connect a VNC client to `localhost:5901`. The password is the image's
VNC password setting, if you set one. Never publish VNC on a public address.

### 7. Testing the connection

```bash
# is the name resolvable and the port open from the backend container?
docker compose exec backend python -c "import socket; socket.create_connection(('<ib-gateway-container-name>', 4004), 5); print('port open')"

# full API handshake
docker compose exec backend python -c "
import asyncio
from ib_async import IB
async def main():
    ib = IB()
    await ib.connectAsync('<ib-gateway-container-name>', 4004, clientId=99, timeout=10)
    print(ib.isConnected(), ib.managedAccounts())
    ib.disconnect()
asyncio.run(main())"

# who is on the network
docker network inspect ib-net --format '{{range .Containers}}{{.Name}} {{end}}'
```

| Symptom | Likely cause |
|---|---|
| `Errno 111 Connection refused` | wrong host/port (localhost, or 4002 instead of 4004), or gateway not started |
| Name does not resolve | backend or gateway not on `ib-net` |
| Port open but the handshake times out | gateway waiting for login or 2FA; look at VNC and `docker logs` |
| Connects, then drops | competing login on the same account, or a clashing client ID |
| "IBKR not connected" 503 after hours | socket closed by the daily restart; needs on-demand reconnect |

## Database

Postgres runs in the `postgres` container. Credentials come from the same env
file (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`) and are applied
only when the data volume is first created.

- Database names with capitals or a leading digit must be double-quoted in SQL.
  `30_ReviewApp` and `30_reviewapp` are different databases. Use one spelling
  in `POSTGRES_DB`, the healthcheck, `DATABASE_URL` and every `psql -d`.
- The backend creates its tables at startup, so restore into an **empty**
  database, with the backend stopped.
- The healthcheck (`pg_isready`) does not verify the database name.

### Dump from a Heroku database

```bash
DATABASE_URL=$(heroku config:get DATABASE_URL --app <app-name>)
docker run --rm postgres:17 pg_dump "$DATABASE_URL" --no-owner --no-acl > dump.sql

head -3 dump.sql                      # must start with: -- PostgreSQL database dump
grep -c "^CREATE TABLE" dump.sql      # must be greater than 0
```

Run this in WSL or Linux, not PowerShell (PowerShell's `>` writes UTF-16).
Always check the file before copying it: if the command failed, the error
message ends up inside `dump.sql`.

### Restore

```bash
docker compose stop backend
docker exec -it <project>-postgres psql -U postgres -l
docker exec -it <project>-postgres psql -U postgres -c 'DROP DATABASE IF EXISTS "<database>" WITH (FORCE);'
docker exec -it <project>-postgres psql -U postgres -c 'CREATE DATABASE "<database>";'
docker exec -i  <project>-postgres psql -U postgres -d <database> -v ON_ERROR_STOP=1 < dump.sql
docker compose start backend
```

`WITH (FORCE)` terminates the backend's connection pool sessions. `DROP` deletes
all data in that database. The dump holds real data: do not commit it
(`*.sql`, `*.dump` are in `.gitignore`) and delete it from the VM after the
restore is verified.

## Viewing the app on the VM

The frontend is published on the VM's loopback only. Use an SSH tunnel:

```bash
ssh -L 8080:127.0.0.1:3000 <user>@<vm-ip>
```

Open `http://localhost:8080`. If Windows refuses the bind
(`bind [127.0.0.1]:3000: Permission denied`), pick another local port; the first
number is the local port, the second is the VM's. Use `-N` for a tunnel with
no shell. For access without a tunnel, put a reverse proxy with HTTPS and
authentication in front instead of publishing port 3000.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Browser calls `127.0.0.1:8000`, `ERR_CONNECTION_REFUSED` | `api_prefix.ts` has a full URL. Set `'/api'` and rebuild the frontend |
| `404 {"detail":"Not Found"}` through `:3000/api/...` | rewrite strips `/api`. Destination must be `${BACKEND_URL}/api/:path*` (if routes are under `/api`) |
| Frontend log `getaddrinfo EAI_AGAIN backend` | backend container is stopped or not on the compose network |
| `database "..." does not exist` | name in `DATABASE_URL` differs from the created one, including case |
| `database ... is being accessed by other users` | stop the backend, or use `DROP DATABASE ... WITH (FORCE)` |
| Build: `Distribution not found at ... C:/...` | stale `uv.lock`. Delete it and run `uv lock` |
| Build: `declared as external, but could not be found` | run `docker network create ib-net` |
| `permission denied` creating links under `/home/<user>/codebase` | created earlier with `sudo`; fix ownership of those directories |
| Symlink ends up as `dir/dir` | `ln -s` into an existing directory creates the link inside it. Remove the directory and link again |

## Getting started for a new project

1. Copy this folder, rename to e.g. `27_MyApp`.
2. Create `<env-repo>/27_MyApp.env` from `.env.example`.
3. Set the env file name in `backend/core/config.py` (`ENV_FILE`).
4. Update the FastAPI title/description in `backend/main.py`.
5. Update the Next.js `metadata.title` in `frontend/app/layout.tsx`.
6. Update names in `docker-compose.yml` (container names, database, ports).
   Host ports must be unique per project on the VM.
7. Backend: `cd backend && uv sync && uv run uvicorn main:app --reload`
8. Frontend: `cd frontend && npm install && npm run dev`
9. With the backend running, `npm run gen:types` to refresh API types.
10. For Docker: `uv lock`, commit `uv.lock`, then `docker compose up -d --build`.
