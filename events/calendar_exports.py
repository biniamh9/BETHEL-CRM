import calendar
from datetime import timedelta, timezone as dt_timezone

from django.utils import timezone


def ics_escape(value):
    return str(value or "").replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def calendar_ics(occurrences, title):
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH", "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H",
        "PRODID:-//Bethel Eritrean Church//Church Calendar//EN",
        f"X-WR-CALNAME:{ics_escape(title)}",
    ]
    stamp = timezone.now().astimezone(dt_timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for occurrence in occurrences:
        event = occurrence.event
        lines.extend(["BEGIN:VEVENT", f"UID:event-{event.pk}-{occurrence.date.isoformat()}@betheleritreanchurch.org", f"DTSTAMP:{stamp}"])
        if event.all_day:
            lines.append(f"DTSTART;VALUE=DATE:{occurrence.start:%Y%m%d}")
            end_date = occurrence.end.date() if occurrence.end else occurrence.date
            lines.append(f"DTEND;VALUE=DATE:{end_date + timedelta(days=1):%Y%m%d}")
        else:
            start = occurrence.start.astimezone(dt_timezone.utc)
            end = (occurrence.end or occurrence.start + timedelta(hours=1)).astimezone(dt_timezone.utc)
            lines.extend([f"DTSTART:{start:%Y%m%dT%H%M%SZ}", f"DTEND:{end:%Y%m%dT%H%M%SZ}"])
        lines.extend([
            f"SUMMARY:{ics_escape(event.title)}",
            f"DESCRIPTION:{ics_escape(event.description)}",
            f"LOCATION:{ics_escape(event.location)}",
            "END:VEVENT",
        ])
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def calendar_pdf(year, month, occurrences, title):
    """Create a dependency-free, landscape letter PDF month calendar."""
    width, height = 792, 612
    left, right, top, bottom = 36, 36, 72, 36
    grid_width = width - left - right
    header_height = 24
    weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(year, month)
    grid_height = height - top - bottom
    row_height = (grid_height - header_height) / len(weeks)
    cell_width = grid_width / 7
    by_day = {}
    for occurrence in occurrences:
        by_day.setdefault(occurrence.date, []).append(occurrence)

    def safe(value):
        return str(value).encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    commands = ["0.08 0.14 0.27 rg", f"0 0 {width} {height} re f", "1 1 1 rg"]

    def text(x, y, size, value, bold=False, color="1 1 1"):
        font = "F2" if bold else "F1"
        commands.append(f"{color} rg BT /{font} {size} Tf {x:.1f} {y:.1f} Td ({safe(value)}) Tj ET")

    text(left, height - 36, 22, f"{calendar.month_name[month]} {year}", True)
    text(left, height - 55, 9, title, False, "0.78 0.66 0.30")
    grid_top = height - top
    commands.extend(["0.78 0.66 0.30 RG", "0.7 w"])
    for index, weekday in enumerate(("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")):
        x = left + index * cell_width
        commands.append(f"{x:.1f} {grid_top - header_height:.1f} {cell_width:.1f} {header_height:.1f} re S")
        text(x + 7, grid_top - 16, 9, weekday, True, "0.92 0.86 0.70")
    for row, week in enumerate(weeks):
        y_top = grid_top - header_height - row * row_height
        y_bottom = y_top - row_height
        for column, day in enumerate(week):
            x = left + column * cell_width
            commands.append(f"{x:.1f} {y_bottom:.1f} {cell_width:.1f} {row_height:.1f} re S")
            muted = day.month != month
            text(x + 6, y_top - 14, 9, day.day, True, "0.45 0.49 0.57" if muted else "1 1 1")
            if not muted:
                for item_index, occurrence in enumerate(by_day.get(day, [])[:4]):
                    label = occurrence.event.title
                    if not occurrence.event.all_day:
                        label = f"{timezone.localtime(occurrence.start):%-I:%M%p} {label}"
                    if len(label) > 25:
                        label = label[:23] + "..."
                    text(x + 6, y_top - 29 - item_index * 12, 7, label, item_index == 0, "0.88 0.89 0.92")
                if len(by_day.get(day, [])) > 4:
                    text(x + 6, y_top - 77, 7, f"+{len(by_day[day]) - 4} more", False, "0.78 0.66 0.30")
    text(left, 16, 7, "Generated from the Bethel CRM church calendar", False, "0.55 0.59 0.67")
    stream = "\n".join(commands).encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] /Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(output)
