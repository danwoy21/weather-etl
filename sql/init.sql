CREATE TABLE IF NOT EXISTS hourly_weather (
id SERIAL PRIMARY KEY, 
city TEXT NOT NULL, 
observed_at TIMESTAMP NOT NULL, 
temp_c REAL, 
precipitation REAL, 
wind_kmh REAL, 
UNIQUE (city, observed_at) 
); 
