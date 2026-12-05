import csv
import re
from datetime import date
from io import StringIO


MONTHS = {
    "january": 1, "jan": 1, "february": 2, "febuary": 2, "feb": 2,
    "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5,
    "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9, "october": 10, "oct": 10,
    "november": 11, "nov": 11, "december": 12, "dec": 12,
}


def parse_birthday(value):
    value = value.strip().replace("**", "")
    numeric = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", value)
    if numeric:
        month, day, year = map(int, numeric.groups())
        year = year + 2000 if year < 100 else year
        parsed = date(year, month, day)
        return parsed, month, day
    named = re.fullmatch(r"([A-Za-z]+)\s+(\d{1,2})(?:\s*,?\s*(\d{4}))?", value)
    if not named or named.group(1).lower() not in MONTHS:
        raise ValueError(f'Birthday "{value}" was not recognized.')
    month, day = MONTHS[named.group(1).lower()], int(named.group(2))
    year = int(named.group(3)) if named.group(3) else None
    date(year or 2000, month, day)
    return (date(year, month, day) if year else None), month, day


def parse_roster(text):
    rows = []
    for line_number, raw in enumerate(text.splitlines(), 1):
        raw = raw.strip()
        if not raw:
            continue
        columns = next(csv.reader(StringIO(raw), delimiter="\t" if "\t" in raw else ","))
        columns = [column.strip().replace("**", "") for column in columns]
        if any(column.lower() in {"full name", "dob", "no"} for column in columns):
            continue
        if len(columns) >= 3 and columns[0].isdigit():
            name, birthday = columns[1], ",".join(columns[2:]).strip()
        elif len(columns) >= 2:
            name, birthday = columns[0], ",".join(columns[1:]).strip()
        else:
            raise ValueError(f"Line {line_number}: include a full name and birthday.")
        parts = name.split()
        if not parts:
            raise ValueError(f"Line {line_number}: the name is empty.")
        first_name = parts[0].title()
        last_name = parts[-1].title() if len(parts) > 1 else ""
        middle_name = " ".join(part.title() for part in parts[1:-1])
        try:
            birth_date, birth_month, birth_day = parse_birthday(birthday)
        except ValueError as exc:
            raise ValueError(f"Line {line_number}: {exc}") from exc
        rows.append({
            "first_name": first_name, "middle_name": middle_name, "last_name": last_name,
            "birth_date": birth_date, "birth_month": birth_month, "birth_day": birth_day,
        })
    if not rows:
        raise ValueError("No roster rows were found.")
    return rows
