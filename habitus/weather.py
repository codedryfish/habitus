"""The sole external request. Never follow redirects or inherit HTTP proxies."""

import math
from datetime import timedelta

import httpx

from .config import Config
from .db import Row

URL = "https://api.open-meteo.com/v1/forecast"
DAILY = "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"


def condition(code: int) -> str:
    if code in (0, 1, 2, 3):
        return ["Clear sky", "Mainly clear", "Partly cloudy", "Overcast"][code]
    for codes, label in [
        ((45, 48), "Fog"),
        ((51, 53, 55, 56, 57), "Drizzle"),
        ((61, 63, 65, 66, 67), "Rain"),
        ((71, 73, 75, 77, 85, 86), "Snow"),
        ((80, 81, 82), "Showers"),
        ((95, 96, 99), "Thunderstorms"),
    ]:
        if code in codes:
            return label
    return f"WMO {code}"


def forecast(config: Config) -> Row:
    info: Row = {"city": config.city, "days": [], "error": None}
    if not config.weather_enabled:
        return {**info, "error": "Forecast disabled in settings"}
    try:
        params = {
            "latitude": config.latitude,
            "longitude": config.longitude,
            "daily": DAILY,
            "timezone": config.timezone,
            "forecast_days": 2,
        }
        with (config.data / "egress.log").open("a") as log:
            log.write(f"{config.now().isoformat()} GET {URL} Open-Meteo\n")
        response = httpx.get(
            URL,
            params=params,
            timeout=config.weather_timeout,
            follow_redirects=False,
            trust_env=False,
        )
        response.raise_for_status()
        daily = response.json()["daily"]
        days = []
        for i in range(2):
            high, low, rain, code = (float(daily[k][i]) for k in DAILY.split(","))
            day = daily["time"][i]
            if (
                day != (config.now().date() + timedelta(days=i)).isoformat()
                or not all(map(math.isfinite, (high, low, rain, code)))
                or low > high
                or not 0 <= rain <= 100
            ):
                raise ValueError("Invalid or out-of-date forecast")
            days.append(
                {
                    "day": day,
                    "tmax": high,
                    "tmin": low,
                    "rain": rain,
                    "code": int(code),
                    "condition": condition(int(code)),
                }
            )
        info["days"] = days
    except (
        httpx.HTTPError,
        OSError,
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        OverflowError,
    ) as exc:
        reason = (
            f"HTTP {exc.response.status_code}"
            if isinstance(exc, httpx.HTTPStatusError)
            else type(exc).__name__
        )
        info["error"] = f"Forecast unavailable · {reason}"
    return info
