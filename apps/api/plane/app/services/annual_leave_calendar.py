# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from datetime import timedelta

from rest_framework import serializers
from rest_framework.exceptions import ValidationError


def default_working_days():
    return [0, 1, 2, 3, 4]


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
