# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from datetime import date, datetime, time, timedelta

from rest_framework import serializers
from rest_framework.exceptions import ValidationError


def default_working_days():
    return [0, 1, 2, 3, 4]


DEFAULT_WORK_HOURS = {
    "work_start": "08:00",
    "lunch_start": "12:00",
    "lunch_end": "13:00",
    "work_end": "17:00",
}


def parse_hhmm(value):
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        raise ValidationError("Enter time as HH:MM.")
    try:
        hours, minutes = (int(part) for part in value.split(":"))
    except ValueError as exc:
        raise ValidationError("Enter time as HH:MM.") from exc
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValidationError("Enter a valid time.")
    return hours * 60 + minutes


def format_hhmm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def validate_working_hours(attrs, instance=None):
    """Validate period hours. Partial updates inherit the saved period values."""
    values = {}
    for key, default in DEFAULT_WORK_HOURS.items():
        value = attrs.get(key, getattr(instance, key, default))
        parse_hhmm(value)
        values[key] = value
    starts = [parse_hhmm(values[key]) for key in ("work_start", "lunch_start", "lunch_end", "work_end")]
    if not starts == sorted(starts) or len(set(starts)) != len(starts):
        raise ValidationError(
            {"work_start": "Working hours must be work start, lunch start, lunch end, then work end."}
        )
    attrs.update({key: format_hhmm(parse_hhmm(value)) for key, value in values.items()})
    attrs["default_day_minutes"] = (starts[3] - starts[0]) - (starts[2] - starts[1])
    if not 30 <= attrs["default_day_minutes"] <= 1440:
        raise ValidationError({"work_start": "Working time must total between 30 minutes and 24 hours."})
    return attrs


def period_intervals(period, local_date):
    holidays = {item["date"] for item in (getattr(period, "holidays", None) or [])}
    if local_date.weekday() not in (getattr(period, "working_days", None) or default_working_days()):
        return []
    if local_date.isoformat() in holidays:
        return []
    return [
        (
            parse_hhmm(getattr(period, "work_start", DEFAULT_WORK_HOURS["work_start"])),
            parse_hhmm(getattr(period, "lunch_start", DEFAULT_WORK_HOURS["lunch_start"])),
        ),
        (
            parse_hhmm(getattr(period, "lunch_end", DEFAULT_WORK_HOURS["lunch_end"])),
            parse_hhmm(getattr(period, "work_end", DEFAULT_WORK_HOURS["work_end"])),
        ),
    ]


def calculate_range(from_date, from_time, to_date, to_time, periods_by_year):
    """Return immutable local-day segments for a half-open date/time range."""
    start = parse_hhmm(from_time)
    end = parse_hhmm(to_time)
    start_at = datetime.combine(from_date, time.min) + timedelta(minutes=start)
    end_at = datetime.combine(to_date, time.min) + timedelta(minutes=end)
    if end_at <= start_at:
        raise ValidationError("The end time must be after the start time.")
    if (to_date - from_date).days >= 366:
        raise ValidationError("Select at most 366 calendar days per request.")
    segments = []
    current = from_date
    while current <= to_date:
        period = periods_by_year.get(current.year)
        if period is None:
            raise ValidationError(f"There is no open leave period for {current.year}.")
        lower = start if current == from_date else 0
        upper = end if current == to_date else 1440
        for interval_start, interval_end in period_intervals(period, current):
            segment_start = max(lower, interval_start)
            segment_end = min(upper, interval_end)
            if segment_end > segment_start:
                segments.append(
                    {
                        "date": current.isoformat(),
                        "start_minute": segment_start,
                        "end_minute": segment_end,
                        "minutes": segment_end - segment_start,
                    }
                )
        current += timedelta(days=1)
    if not segments:
        raise ValidationError("The selected time contains no working minutes.")
    by_year = {}
    for segment in segments:
        year = date.fromisoformat(segment["date"]).year
        by_year[year] = by_year.get(year, 0) + segment["minutes"]
    return {
        "segments": segments,
        "total_minutes": sum(by_year.values()),
        "breakdown_by_year": [{"year": year, "minutes": minutes} for year, minutes in sorted(by_year.items())],
    }


def validate_calendar(attrs, instance):
    if "working_days" in attrs:
        days = attrs["working_days"]
        if (
            not isinstance(days, list)
            or not days
            or any(type(day) is not int or day not in range(7) for day in days)
            or len(set(days)) != len(days)
        ):
            raise ValidationError({"working_days": "Select distinct working days from Monday to Sunday."})
        attrs["working_days"] = sorted(days)
    if "holidays" in attrs:
        year = instance.year if instance else attrs["year"]
        holidays = attrs["holidays"]
        if not isinstance(holidays, list) or len(holidays) > 366:
            raise ValidationError({"holidays": "Provide a list of holiday dates and names."})
        by_date = {}
        for holiday in holidays:
            if not isinstance(holiday, dict):
                raise ValidationError({"holidays": "Each holiday needs a date and name."})
            date = serializers.DateField().run_validation(holiday.get("date"))
            name = holiday.get("name")
            if date.year != year or date in by_date:
                raise ValidationError({"holidays": f"Each holiday must have a unique date in {year}."})
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120 or "\x00" in name:
                raise ValidationError({"holidays": "Enter a holiday name of up to 120 characters."})
            by_date[date] = name.strip()
        attrs["holidays"] = [{"date": date.isoformat(), "name": name} for date, name in sorted(by_date.items())]
    return attrs


def _ranges(raw_days):
    if not isinstance(raw_days, list) or not raw_days:
        raise ValidationError("Select at least one leave date.")
    date_field = serializers.DateField()
    total = 0
    for row in raw_days:
        if not isinstance(row, dict):
            raise ValidationError("Enter a date and duration for each leave day.")
        start = date_field.run_validation(row.get("date"))
        end = date_field.run_validation(row["end_date"]) if "end_date" in row else start
        if start > end:
            raise ValidationError("The end date must be on or after the start date.")
        if "end_date" in row and row.get("unit") != "full_day":
            raise ValidationError("Use full days for a date range.")
        total += (end - start).days + 1
        # ponytail: bound daily expansion to one leap year. Split longer absences across requests.
        if total > 366:
            raise ValidationError("Select at most 366 calendar days per request.")
        yield row, start, end


def request_years(raw_days):
    return {year for _, start, end in _ranges(raw_days) for year in range(start.year, end.year + 1)}


def expand_days(raw_days, periods_by_year):
    holidays = {item["date"] for period in periods_by_year.values() for item in period.holidays}
    result = []
    for row, start, end in _ranges(raw_days):
        before = len(result)
        for offset in range((end - start).days + 1):
            date = start + timedelta(days=offset)
            period = periods_by_year.get(date.year)
            if not period:
                raise ValidationError(f"There is no open leave period for {date.year}.")
            if date.weekday() not in period.working_days or date.isoformat() in holidays:
                if "end_date" not in row:
                    raise ValidationError(f"{date} is not a working day.")
                continue
            result.append({**row, "date": date.isoformat()})
        if len(result) == before:
            raise ValidationError("The selected range contains no working days.")
    return result
