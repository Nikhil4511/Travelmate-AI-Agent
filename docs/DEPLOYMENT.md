# Deployment (single host, Docker Compose + Caddy)

Status: the compose file, Caddyfile and scripts were validated offline and the Caddyfile (TLS, headers, CSP, WebSocket) was exercised
in the sandbox with a real Caddy binary in front of the real app. **Docker image builds and the full prod stack were NOT RUN**
(no Docker daemon in the build sandbox) and real Let's Encrypt issuance was NOT RUN. Expect to fix small things on first boot.

## Topology
Only Caddy publishes ports (80/443). Postgres, Redis, API, worker and Streamlit live on a private network.
A one-off `migrate` service runs `alembic upgrade head`; backend and worker start only after it succeeds.

## First deploy (server with Docker, DNS A/AAAA record pointing at it, ports 80 and 443 open)
```powershell
# on your PC, in the repo root (creates .env.production with generated secrets; never commit it)
python scripts\generate_env.py --production
# edit .env.production: DOMAIN, ACME_EMAIL, NOMINATIM_USER_AGENT (real contact), OPENAI_API_KEY, LLM_ENABLED=true
# copy the project + .env.production to the server (scp / rsync), then ON THE SERVER:
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
docker compose -f docker-compose.prod.yml --env-file .env.production ps
docker compose -f docker-compose.prod.yml --env-file .env.production logs -f migrate backend worker caddy
```
Then open `https://<DOMAIN>`, register, create a trip, press "Plan this trip".

## Local smoke test of the prod stack (no real domain)
Set `DOMAIN=localhost` in `.env.production`; Caddy issues a local, untrusted certificate (browser warning is expected).

## Updates and rollback
Set `APP_VERSION=<tag>` in `.env.production`, rebuild with `up -d --build`. Images are tagged `travelmate-*:${APP_VERSION}`;
to roll back, set the previous tag and `up -d` (rebuild if the old image was pruned). Migrations only move forward:
take a backup before every update.

## Backups (Linux server, repo root)
```sh
sh scripts/backup_db.sh                       # writes backups/travelmate-<UTC>.sql.gz (mode 600)
sh scripts/restore_db.sh backups/<file>.sql.gz   # destructive, asks you to type RESTORE
```
Copy backups off the host. Test a restore at least once. Redis holds only queue/rate-limit state and needs no backup.

## Pre-launch checklist
- [ ] `.env.production` is not in git; secrets are the generated ones; file mode 600
- [ ] DNS resolves; ports 80/443 open; nothing else published (`docker compose ... ps`)
- [ ] `ENVIRONMENT=production` accepted (the app refuses weak/default secrets)
- [ ] OpenAI key set, spend limit configured in your OpenAI account
- [ ] LangSmith: leave `TRACE_REDACTION_ENABLED=true` unless you accept free text in traces
- [ ] A backup exists and a restore was rehearsed
- [ ] Run the live checks from DEVELOPMENT_LOG (verification table) against the deployed stack

## Scaling notes / known limits
- Sessions live in Streamlit process memory: run ONE frontend replica (restart logs users out).
- Backend and worker scale horizontally (add replicas / `deploy.replicas`); one active run per trip is enforced in the DB.
- Postgres/Redis are single containers; move to managed services for HA.
- No e-mail verification, 2FA, run cancellation or streaming yet.
