# Weather Data ETL

This project retrieves current weather by geographic coordinates for Alexandria, Cairo, Giza, Tanta, and Mansoura, then validates and loads the observations into `WeatherDB.dbo.WeatherData`. The CSV and database preserve the city IDs and names returned by OpenWeather, which may be the names of local districts.

## Setup

1. Install Python 3.10 or newer, Microsoft SQL Server, and Microsoft ODBC Driver 18 for SQL Server.
2. Install the Python dependencies.

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Create an [OpenWeather account](https://home.openweathermap.org/users/sign_up) and generate an API key from the account dashboard. Set `OPENWEATHER_API_KEY` in the environment of the process that runs the pipeline. The endpoint is `https://api.openweathermap.org/data/2.5/weather`. The request sends `lat`, `lon`, `appid`, and `units=metric` for Celsius and metres per second. [OpenWeather Current Weather API](https://openweathermap.org/api/current)
4. Execute [sql/create_database.sql](sql/create_database.sql) in SQL Server Management Studio using an account with permission to create the database. For a local SQL Server Express instance with Windows authentication, run the following command.

   ```powershell
   sqlcmd -S '.\SQLEXPRESS' -E -C -b -i sql/create_database.sql
   ```

5. Set `WEATHER_SQL_CONNECTION_STRING` in the environment. This Windows authentication example is for a local SQL Server Express instance. The runtime account needs `SELECT` and `INSERT` on `dbo.WeatherData`.

   ```powershell
   $env:WEATHER_SQL_CONNECTION_STRING = 'DRIVER={ODBC Driver 18 for SQL Server};SERVER=.\SQLEXPRESS;DATABASE=WeatherDB;Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate=yes;'
   ```

   For a server with a trusted certificate, use `TrustServerCertificate=no`. Keep the OpenWeather key and any SQL passwords in the environment outside the submission.

## Run the pipeline

```powershell
python main.py
```

Use `python main.py --explore` to display the HTTP status and JSON for Cairo without loading. A live run requests all five locations, saves the successful JSON responses, transforms and validates the rows, and inserts new observations. It skips individual city failures and stops on HTTP 401 or 403. Transient failures receive up to three retries with 2-, 4-, and 8-second waits. HTTP 429 accepts a valid `Retry-After` delay of up to 60 seconds, including HTTP-date values. Each request has a 10-second timeout.

| File | Contents |
| --- | --- |
| [data/raw_weather_data.json](data/raw_weather_data.json) | Successful responses from the live extraction |
| [data/transformed_weather_data.csv](data/transformed_weather_data.csv) | 18 validated columns |
| [data/rejected_records.csv](data/rejected_records.csv) | Failed rows with the fields that failed validation |
| [logs/etl.log](logs/etl.log) | UTC timestamps, stage results, retries, and record counts |
| [sql/analysis_queries.sql](sql/analysis_queries.sql) | Five required business queries, including duplicate-key verification |

The pipeline computes temperature minus feels-like temperature in Pandas. Missing optional values become SQL NULL. CSV timestamps include the UTC offset. SQL Server stores those same UTC values in `DATETIME2` columns. Each load commits as one transaction and rolls back if an insert fails. The unique business key is `(CityID, ObservationDateTime)`.

## Test and replay

```powershell
python -m unittest discover -s tests -v
python main.py --replay data/raw_weather_data.json
```

Repeat the replay command three times against the same database to reproduce the idempotency check. Query `SELECT COUNT_BIG(*) FROM dbo.WeatherData` and compare the original rows immediately after the first load and each replay. The database count and stored `LoadDateTime` values should stay unchanged. Query 5 in [analysis_queries.sql](sql/analysis_queries.sql) should return no rows.

- [API exploration](evidence/api_exploration.txt) contains a live HTTP 200 and JSON response.
- [SQL Server replay results](evidence/sql_replay.txt) record live database counts and complete row comparisons.
- SQL Server query screenshots show the [five original rows](evidence/sql_server_records.png) and [all ten rows after the second live batch](evidence/sql_server_records_after.png).

[Automated test results](evidence/unit_tests.txt) cover the following scenarios. HTTP and database exceptions are simulated.

| Test | Verified behavior |
| --- | --- |
| TC01 | Five metric requests use the configured coordinates and timeout. Successful results are saved as raw JSON. |
| TC02 | HTTP 401 and 403 stop extraction and preserve earlier responses. |
| TC03 | HTTP 400 and 404 skip the affected city and continue. |
| TC04 | HTTP 429 honors the retry header, applies the maximum wait, and falls back to the default delay for an invalid header. |
| TC05 | HTTP 500, 502, 503, and 504 exhaust four attempts and continue with the next city. |
| TC06 | Timeouts and connection errors retry. Credential values stay out of error logs. |
| TC07 | Malformed JSON is skipped. Invalid rows are rejected, optional nulls are preserved, and valid duplicate keys are collapsed. |
| TC08 | Three replays skip an existing key. Only the first run issues an insert. |
| TC09 | A connection failure is logged without exposing the connection string. |
| TC10 | An unexpected insert failure rolls the transaction back and closes the cursor and connection. |
