USE master;
GO

IF DB_ID(N'WeatherDB') IS NULL
    CREATE DATABASE WeatherDB;
GO

USE WeatherDB;
GO

IF OBJECT_ID(N'dbo.WeatherData', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.WeatherData (
        WeatherID BIGINT IDENTITY(1,1) NOT NULL,
        CityID INT NOT NULL,
        CityName NVARCHAR(100) NOT NULL,
        CountryCode CHAR(2) NOT NULL,
        Latitude DECIMAL(9,6) NOT NULL,
        Longitude DECIMAL(9,6) NOT NULL,
        Temperature DECIMAL(8,2) NOT NULL,
        FeelsLike DECIMAL(8,2) NULL,
        MinTemperature DECIMAL(8,2) NULL,
        MaxTemperature DECIMAL(8,2) NULL,
        Humidity INT NOT NULL,
        Pressure INT NULL,
        WindSpeed DECIMAL(8,2) NOT NULL,
        Cloudiness INT NOT NULL,
        WeatherCondition NVARCHAR(100) NULL,
        WeatherDescription NVARCHAR(255) NULL,
        TemperatureDifference DECIMAL(8,2) NULL,
        ObservationDateTime DATETIME2 NOT NULL,
        LoadDateTime DATETIME2 NOT NULL,
        CONSTRAINT PK_WeatherData PRIMARY KEY (WeatherID),
        CONSTRAINT UQ_WeatherData_City_Observation UNIQUE (CityID, ObservationDateTime),
        CONSTRAINT CK_WeatherData_Humidity CHECK (Humidity BETWEEN 0 AND 100),
        CONSTRAINT CK_WeatherData_Cloudiness CHECK (Cloudiness BETWEEN 0 AND 100),
        CONSTRAINT CK_WeatherData_WindSpeed CHECK (WindSpeed >= 0)
    );
END;
GO
