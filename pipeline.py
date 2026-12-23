import logging
import os
import sys

import pandas as pd
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from sqlalchemy import create_engine, text
from urllib3.util.retry import Retry

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("weather_etl")


def get_engine():
    url = os.getenv("DATABASE_URL")
    if url:
        # Neon gives "postgresql://..."; pin the driver we actually install.
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                url = "postgresql+psycopg2://" + url[len(prefix):]
                break
    else:
        url = (
            f"postgresql+psycopg2://{os.getenv('DB_USER')}:{os.getenv('DB_PASSWORD')}"
            f"@{os.getenv('DB_HOST')}:{os.getenv('DB_PORT')}/{os.getenv('DB_NAME')}"
        )
    return create_engine(url)


def build_session():
    retry = Retry(
        total=3,
        backoff_factor=2,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def extract(lat=-6.2, lon=106.8):
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": "temperature_2m,precipitation,windspeed_10m",
        "timezone": "Asia/Jakarta",
    }
    log.info("Extract: requesting forecast (lat=%s, lon=%s)", lat, lon)
    r = build_session().get(url, params=params, timeout=30)
    r.raise_for_status()
    raw = r.json()
    if "hourly" not in raw:
        raise ValueError("API response has no 'hourly' key")
    log.info("Extract: received %d hourly records", len(raw["hourly"]["time"]))
    return raw


def transform(raw):
    df = pd.DataFrame(raw["hourly"])
    df = df.rename(columns={
        "time": "observed_at",
        "temperature_2m": "temp_c",
        "windspeed_10m": "wind_kmh",
    })
    df["observed_at"] = pd.to_datetime(df["observed_at"])
    df["city"] = "Jakarta"
    before = len(df)
    df = df.dropna()
    log.info("Transform: %d rows kept, %d dropped (null values)", len(df), before - len(df))
    return df


def load(df, engine):
    insert_sql = text("""
        INSERT INTO hourly_weather (city, observed_at, temp_c, precipitation, wind_kmh)
        VALUES (:city, :observed_at, :temp_c, :precipitation, :wind_kmh)
        ON CONFLICT (city, observed_at) DO UPDATE SET
            temp_c = EXCLUDED.temp_c,
            precipitation = EXCLUDED.precipitation,
            wind_kmh = EXCLUDED.wind_kmh
    """)
    count_sql = text("SELECT COUNT(*) FROM hourly_weather")
    with engine.begin() as conn:
        before = conn.execute(count_sql).scalar()
        conn.execute(insert_sql, df.to_dict(orient="records"))
        after = conn.execute(count_sql).scalar()
    inserted = after - before
    log.info("Load: %d new rows inserted, %d existing rows refreshed", inserted, len(df) - inserted)


def main():
    log.info("Pipeline started")
    engine = get_engine()
    log.info("Target database host: %s", engine.url.host)
    raw = extract()
    df = transform(raw)
    load(df, engine)
    log.info("Pipeline finished")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("Pipeline failed")
        sys.exit(1)
