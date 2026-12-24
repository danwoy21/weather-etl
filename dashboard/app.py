import os

import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text

st.set_page_config(page_title="Jakarta Weather", page_icon="🌦️", layout="wide")


def get_database_url():
    url = os.getenv("DATABASE_URL")
    if not url:
        try:
            url = st.secrets["DATABASE_URL"]
        except Exception:
            url = None
    if not url:
        st.error("DATABASE_URL is not configured.")
        st.stop()
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg2://" + url[len(prefix):]
    return url


@st.cache_resource
def get_engine():
    return create_engine(get_database_url(), pool_pre_ping=True)


@st.cache_data(ttl=3600)
def load_data():
    query = text(
        "SELECT city, observed_at, temp_c, precipitation, wind_kmh "
        "FROM hourly_weather ORDER BY observed_at"
    )
    with get_engine().connect() as conn:
        return pd.read_sql(query, conn)


df = load_data()
if df.empty:
    st.warning("No data yet. Run the pipeline first.")
    st.stop()

df["observed_at"] = pd.to_datetime(df["observed_at"])
df["date"] = df["observed_at"].dt.date

st.title("🌦️ Jakarta Weather Dashboard")
st.caption(
    "Hourly weather forecasts collected daily by an ETL pipeline "
    "(Open-Meteo → PostgreSQL on Neon → this dashboard). "
    "Values are model forecasts, not station observations."
)

min_d, max_d = df["date"].min(), df["date"].max()
with st.sidebar:
    st.header("Filters")
    selected = st.date_input(
        "Date range", value=(min_d, max_d), min_value=min_d, max_value=max_d
    )

if not (isinstance(selected, tuple) and len(selected) == 2):
    st.info("Pick an end date to apply the filter.")
    st.stop()

start, end = selected
view = df[(df["date"] >= start) & (df["date"] <= end)]
if view.empty:
    st.warning("No data in the selected range.")
    st.stop()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Avg temperature", f"{view['temp_c'].mean():.1f} °C")
c2.metric("Hottest hour", f"{view['temp_c'].max():.1f} °C")
c3.metric("Total rainfall", f"{view['precipitation'].sum():.1f} mm")
c4.metric("Max wind", f"{view['wind_kmh'].max():.1f} km/h")

st.subheader("Hourly temperature (°C)")
st.line_chart(view.set_index("observed_at")["temp_c"])

daily = (
    view.groupby("date")
    .agg(
        temp_min=("temp_c", "min"),
        temp_avg=("temp_c", "mean"),
        temp_max=("temp_c", "max"),
        rain_mm=("precipitation", "sum"),
        wind_max=("wind_kmh", "max"),
    )
    .round(1)
    .reset_index()
)

st.subheader("Daily rainfall (mm)")
st.bar_chart(daily.set_index("date")["rain_mm"])

st.subheader("Daily summary")
st.dataframe(
    daily.rename(
        columns={
            "date": "Date",
            "temp_min": "Min °C",
            "temp_avg": "Avg °C",
            "temp_max": "Max °C",
            "rain_mm": "Rain (mm)",
            "wind_max": "Max wind (km/h)",
        }
    ),
    hide_index=True,
)

st.caption(
    f"{len(view)} hourly rows from {start} to {end}. "
    "Data is cached for 1 hour. Weather data by Open-Meteo.com (CC BY 4.0)."
)
