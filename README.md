# Weather ETL Pipeline

![Dashboard Preview](docs/dashboard.png)

A containerized ETL pipeline that pulls hourly weather forecasts for Jakarta from the [Open-Meteo](https://open-meteo.com/) API, cleans them with pandas, and loads them into PostgreSQL. The load step is idempotent, so the pipeline can be re-run safely without creating duplicate rows.

> **Status:** ✅ Deployed. A daily GitHub Actions job loads forecasts into Neon, and a public dashboard reads from it. https://jakarta-weather.streamlit.app/

**Live demo:** https://jakarta-weather.streamlit.app/

The app sleeps after 12 hours without visitors. If you see a sleeping page, click the wake-up button and wait a few seconds.

## Architecture

```
GitHub Actions          Open-Meteo API          Neon (PostgreSQL)         Streamlit Community Cloud
(daily cron, 06:17 WIB)
       │                      │                        │                           │
       └─► pipeline.py ──► extract ──► transform ──► load (upsert) ─────────────► dashboard (read-only role)
                         requests      pandas      SQLAlchemy                     Streamlit
```

Locally, the same pipeline runs in Docker Compose against a PostgreSQL 16 container.

## Tech stack

| Layer | Tool |
|---|---|
| Language | Python 3.12 |
| Extract | `requests` |
| Transform | `pandas` |
| Load | `SQLAlchemy` + `psycopg2` |
| Database | PostgreSQL 16 |
| Runtime | Docker, Docker Compose |
| Config | `python-dotenv` (`.env`) |
| Scheduler | GitHub Actions (daily cron) |
| Cloud database | Neon (serverless PostgreSQL) |
| Dashboard | Streamlit, deployed on Streamlit Community Cloud |

## Project structure

```
weather-etl/
├── .github/workflows/
│   └── daily_etl.yml    # scheduled + manual pipeline run
├── dashboard/
│   ├── app.py           # Streamlit dashboard
│   ├── Dockerfile       # for running the dashboard locally
│   └── requirements.txt
├── sql/
│   └── init.sql         # table definition + unique constraint
├── pipeline.py          # extract, transform, load
├── Dockerfile           # image for the pipeline
├── docker-compose.yml   # db, pipeline and dashboard services
├── requirements.txt
├── .env.example
└── README.md
```

## Getting started
To write to a cloud database such as Neon instead of the local container, set `DATABASE_URL` in `.env`; it takes priority over the `DB_*` variables.
# Optional: full connection string (e.g. Neon). Overrides DB_* variables when set.
# DATABASE_URL=postgresql://user:password@host/dbname?sslmode=require


**Prerequisites:** Docker Desktop (with Compose v2) and Git.

**1. Clone and configure**

```bash
git clone <your-repo-url>
cd weather-etl
cp .env.example .env
```

Edit `.env`. The values must match the `POSTGRES_*` variables in `docker-compose.yml` (defaults in this repo: `de_user` / `de_pass`).

**2. Start the database**

```bash
docker compose up -d db
```

The database is exposed on host port **5433** (not 5432) to avoid clashing with a local PostgreSQL install.

**3. Create the table**

```bash
docker compose exec -T db psql -U de_user -d weather < sql/init.sql
```

**4. Run the pipeline**

```bash
docker compose run --rm pipeline
```

Expected output:

```
... | INFO | Pipeline started
... | INFO | Extract: received 168 hourly records
... | INFO | Transform: 168 rows kept, 0 dropped (null values)
... | INFO | Load: 168 new rows inserted, 0 skipped as duplicates
... | INFO | Pipeline finished
```

168 = 7 days × 24 hours, the default forecast window from Open-Meteo.

**5. Check the data**

```bash
docker compose exec db psql -U de_user -d weather -c \
  "SELECT city, DATE(observed_at) AS day, ROUND(AVG(temp_c)::numeric, 1) AS avg_temp_c
   FROM hourly_weather GROUP BY city, DATE(observed_at) ORDER BY day;"
```

You can also connect from a SQL client (DBeaver, psql) at `localhost:5433`, database `weather`.

**6. (Optional) Run the dashboard locally**

Create `.env.dashboard` with a `DATABASE_URL` pointing at the database you want to read, then:

```bash
docker compose --profile dashboard up --build dashboard
```

Open http://localhost:8501.

## Design decisions

- **Idempotent load.** `hourly_weather` has a `UNIQUE (city, observed_at)` constraint and the load uses `INSERT ... ON CONFLICT DO NOTHING`. Running the pipeline several times on the same day does not change the row count.
- **Upsert instead of "first value wins".** The API returns a rolling 7-day *forecast* and the pipeline runs daily. With `DO NOTHING`, each hour would stay frozen at the first prediction it ever appeared with: a forecast made 6 to 7 days ahead, which is the least accurate. With `DO UPDATE`, each hour is refreshed on every run, so its final stored value comes from the last run that included it. The data is still a model forecast, not a station observation. For true observed values, the Open-Meteo historical archive API would be the better source.
- **Secrets stay out of the code.** Credentials are read from `.env`, which is git-ignored and excluded from the Docker image. Only `.env.example` is committed.
- **Pipeline runs in a container.** Anyone can run the project with Docker alone, with no local Python setup. The `pipeline` service uses a Compose profile (`etl`) because it is a one-shot job, not a long-running server, so it does not start with `docker compose up`.
- **Different DB host inside Docker.** From the pipeline container the database is `db:5432`. From the host machine it is `localhost:5433`. Compose overrides `DB_HOST` and `DB_PORT` for the container.
- **Resilient and observable.** API calls retry up to 3 times with exponential backoff on timeouts, 429 and 5xx responses. Every stage logs its row counts, and any failure exits with a non-zero code so a scheduler can detect it.
- **One codebase, local or cloud.** If `DATABASE_URL` is set (e.g. a Neon connection string), the pipeline uses it; otherwise it builds the connection from `DB_*` variables. The driver is pinned to `psycopg2` regardless of the URL prefix.
- **Least-privilege dashboard.** The public dashboard connects with a dedicated `dashboard_ro` role that can only `SELECT` from `hourly_weather`. If its credentials ever leak, the data cannot be modified or deleted. The pipeline uses a separate owner role stored as a GitHub Actions secret.
- **Cached reads.** The dashboard caches query results for one hour. Data changes once a day, so this avoids unnecessary queries and keeps the serverless database from waking up on every page view.

## Known limitations

- GitHub's scheduler is best-effort: runs can start a few minutes late and are occasionally skipped. Because each run covers the next 7 days, a missed run leaves values slightly stale rather than missing. Gaps appear only if the pipeline stays down for more than 7 days.
- In public repositories, scheduled workflows are disabled after 60 days without repository activity. Re-enable them from the Actions tab or push a commit.
- Values are model forecasts, not observations.
- Only one city (Jakarta) is configured.
- The load sends one statement per row, which takes about 30 seconds from GitHub-hosted runners to the Neon database in Singapore. Batching the insert would reduce this.
- The dashboard sleeps after 12 hours without visitors (Streamlit Community Cloud free tier). The first visit after that, and the first query after the Neon compute idles, can take several seconds.

## Roadmap

- [x] Local environment (Docker Compose, PostgreSQL)
- [x] Extract, transform, load with pandas and SQLAlchemy
- [x] Idempotent load (unique constraint + `ON CONFLICT`)
- [x] Containerized pipeline
- [x] Logging and retry on API failure
- [x] Daily scheduling with GitHub Actions
- [x] Cloud database (Neon)
- [x] Public dashboard (Streamlit Community Cloud)
- [ ] Multiple cities
- [ ] Architecture diagram image

## Data source

Weather data by [Open-Meteo.com](https://open-meteo.com/), used under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
