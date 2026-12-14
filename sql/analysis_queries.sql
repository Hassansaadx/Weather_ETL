USE WeatherDB;
GO

-- 1. Latest observation per city.
WITH Ranked AS (
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY CityID ORDER BY ObservationDateTime DESC
    ) AS ObservationRank
    FROM dbo.WeatherData
)
SELECT WeatherID, CityID, CityName, CountryCode, Latitude, Longitude, Temperature,
       FeelsLike, MinTemperature, MaxTemperature, Humidity, Pressure, WindSpeed,
       Cloudiness, WeatherCondition, WeatherDescription, TemperatureDifference,
       ObservationDateTime, LoadDateTime
FROM Ranked
WHERE ObservationRank = 1
ORDER BY CityName, CityID;

-- 2. Hottest city based on the latest reading per city. Include ties.
WITH Ranked AS (
    SELECT CityID, CityName, Temperature, ObservationDateTime,
           ROW_NUMBER() OVER (
               PARTITION BY CityID ORDER BY ObservationDateTime DESC
           ) AS ObservationRank
    FROM dbo.WeatherData
)
SELECT TOP (1) WITH TIES CityID, CityName, Temperature, ObservationDateTime
FROM Ranked
WHERE ObservationRank = 1
ORDER BY Temperature DESC;

-- 3 and 4 group by CityID. Use its latest recorded name for the result label.
-- 3. Average, minimum, and maximum recorded temperature per city.
WITH CityStats AS (
    SELECT CityID, CityName,
           ROW_NUMBER() OVER (PARTITION BY CityID ORDER BY ObservationDateTime DESC) AS Latest,
           AVG(Temperature) OVER (PARTITION BY CityID) AS AvgTemperature,
           MIN(Temperature) OVER (PARTITION BY CityID) AS MinTemperature,
           MAX(Temperature) OVER (PARTITION BY CityID) AS MaxTemperature
    FROM dbo.WeatherData
)
SELECT CityID, CityName, AvgTemperature, MinTemperature, MaxTemperature
FROM CityStats
WHERE Latest = 1
ORDER BY CityName, CityID;

-- 4. Total observations per city.
WITH CityCounts AS (
    SELECT CityID, CityName,
           ROW_NUMBER() OVER (PARTITION BY CityID ORDER BY ObservationDateTime DESC) AS Latest,
           COUNT_BIG(*) OVER (PARTITION BY CityID) AS ObservationCount
    FROM dbo.WeatherData
)
SELECT CityID, CityName, ObservationCount
FROM CityCounts
WHERE Latest = 1
ORDER BY CityName, CityID;

-- 5. Duplicate business keys.
SELECT CityID, ObservationDateTime, COUNT_BIG(*) AS DuplicateCount
FROM dbo.WeatherData
GROUP BY CityID, ObservationDateTime
HAVING COUNT_BIG(*) > 1;
