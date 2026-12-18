# Deploy TravelMate AI on Railway

Five services in one Railway project: **Postgres, Redis, backend, worker, frontend**. Only the frontend is public.
Never put real keys in GitHub; paste them in each service's **Variables** tab on Railway.

NOT RUN: this guide was written from the repo's Dockerfiles and settings, not from a live Railway deploy. Check each
service's Deploy Logs on the first run.

## 1. Project and databases
1. railway.com -> sign in with GitHub -> **New Project -> Deploy from GitHub repo** -> pick the repo (it creates one service; use it as *backend*).
2. **+ New -> Database -> PostgreSQL**, then **+ New -> Database -> Redis**. Keep the default names `Postgres` and `Redis` (the variable references below use these names).

## 2. Secrets to generate (on your PC)
```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```
Run it twice: one value for `SECRET_KEY`, a **different** one for `JWT_SECRET_KEY`. Do not share them.

## 3. backend service
Settings: **Root Directory** `backend`; builder Dockerfile (auto). **Custom Start Command**:
```
sh -c "alembic upgrade head && exec uvicorn app.main:create_app --factory --host :: --port 8000"
```
Variables:

| Name | Value |
|---|---|
| `PORT` | `8000` |
| `ENVIRONMENT` | `production` |
| `SECRET_KEY` / `JWT_SECRET_KEY` | the two generated values |
| `DATABASE_URL` | `postgresql+asyncpg://${{Postgres.PGUSER}}:${{Postgres.PGPASSWORD}}@${{Postgres.PGHOST}}:${{Postgres.PGPORT}}/${{Postgres.PGDATABASE}}` |
| `REDIS_URL` | `${{Redis.REDIS_URL}}` |
| `APP_BASE_URL` | `https://<your-frontend-domain>` (fill after step 5) |
| `CORS_ALLOWED_ORIGINS` | same as `APP_BASE_URL` |
| `TRUST_FORWARDED_FOR` | `true` (backend is private; only the frontend calls it) |
| `NOMINATIM_USER_AGENT` | `TravelMateAI/1.0 (your-email)` (required in production) |
| `LLM_ENABLED` | `true` to use AI |
| `OPENAI_API_KEY`, `OPENAI_MODEL_FAST`, `OPENAI_MODEL_REASONING` | your values (needed when `LLM_ENABLED=true`) |
| `FLIGHTS_PROVIDER`, `HOTELS_PROVIDER` | `serpapi` for real prices (else `demo`) |
| `SERPAPI_API_KEY` | your key (needed for serpapi) |

Do **not** generate a public domain for backend.
If the backend fails to start with `--host ::`, change it to `--host 0.0.0.0` (then private networking may need IPv4; check logs).

### Optional: Razorpay TEST payments (no real money)
Add to **backend** only (never worker/frontend), values from Razorpay dashboard in **Test mode**:
`PAYMENT_PROVIDER=razorpay`, `RAZORPAY_KEY_ID=rzp_test_...`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`.
Live keys (`rzp_live_`) make the backend refuse to start, on purpose. For the webhook the backend needs a public URL
(Settings -> Networking -> Generate Domain) and in Razorpay: Webhooks -> `https://<backend-domain>/payments/webhook`,
event `payment_link.paid`. Without the webhook, the "Check payment status" button still works.

## 4. worker service
**+ New -> GitHub Repo** (same repo). Root Directory `backend`. **Custom Start Command**:
```
arq app.workers.worker.WorkerSettings
```
Give it the **same variables as backend** (copy them; skip `PORT`). The worker must not run migrations.

## 5. frontend service
**+ New -> GitHub Repo** (same repo). Root Directory `frontend`. Variables:

| Name | Value |
|---|---|
| `PORT` | `8501` |
| `API_BASE_URL` | `http://backend.railway.internal:8000` |

Settings -> Networking -> **Generate Domain**. Copy `https://....up.railway.app` into `APP_BASE_URL` and `CORS_ALLOWED_ORIGINS` of backend and worker, then redeploy them.

## 6. Check
- backend Deploy Logs: migrations ran, uvicorn started.
- Open the frontend domain, register, plan a trip.
- Frontend can't reach the API: check `API_BASE_URL` and the backend service name (`backend`).
- Config errors list every missing variable by name (never the values).

## 7. Costs and safety
Railway bills by usage (trial credit, then a paid plan). Keep Postgres/Redis private. Rotate any key that was ever pasted in chat or committed.
