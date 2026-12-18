from datetime import datetime
from zoneinfo import ZoneInfo

from django.db import migrations


OLD_SOURCE = "Imported from the 2027 Kids & Youth Annual Program."
SOURCE = "Imported from the 2027 Kids & Youth Monthly Calendar."
TZ = ZoneInfo("America/New_York")


# date, optional end date, title, event kind, audience, tentative
PROGRAM = [
    ("2027-01-10", None, "Mentorship launch; vision, prayer & enrollment", "meeting", "Kids / Junior and Senior Youth", False),
    ("2027-02-07", None, "Family meeting & student expectations", "meeting", "Kids / Junior", False),
    ("2027-02-13", None, "Mentorship orientation, matching & kids fellowship", "fellowship", "Kids / Junior and Senior Youth", False),
    ("2027-02-27", None, "Community service & evangelism", "outreach", "Senior Youth", False),
    ("2027-03-06", None, "Spring 1: Nature walk & devotional", "youth", "Kids / Junior", False),
    ("2027-03-14", None, "Q1 joint church service", "service", "Kids / Junior and Senior Youth", False),
    ("2027-03-20", None, "Bible quiz & Scripture memorization", "bible", "Kids / Junior", False),
    ("2027-03-27", None, "Spring 2: Bible treasure hunt", "youth", "Kids / Junior", False),
    ("2027-03-28", None, "Easter celebration", "holiday", "Kids / Junior and Senior Youth", False),
    ("2027-04-17", None, "Spring 3: Arts, crafts & fellowship", "fellowship", "Kids / Junior", False),
    ("2027-05-08", None, "Spring 4: Family picnic & outdoor games", "youth", "Kids / Junior", False),
    ("2027-05-15", None, "Community service with adults", "outreach", "Kids / Junior", False),
    ("2027-05-22", None, "Family-Children Activity Day", "youth", "Kids / Junior", False),
    ("2027-05-29", None, "Community Worship Night", "service", "Senior Youth", False),
    ("2027-06-12", None, "Summer 1: Field day", "youth", "Kids / Junior", False),
    ("2027-06-13", None, "Q2 joint church service", "service", "Kids / Junior and Senior Youth", False),
    ("2027-06-20", None, "Graduation & student recognition", "holiday", "Kids / Junior", False),
    ("2027-06-25", "2027-06-26", "Camping retreat", "conference", "Kids / Junior", True),
    ("2027-07-02", "2027-07-04", "Church & Youth Conference", "conference", "Senior Youth", False),
    ("2027-07-10", None, "Summer 2: Sports & teamwork", "youth", "Kids / Junior", False),
    ("2027-07-29", "2027-07-31", "Dallas NA Eritrean Churches Conference", "conference", "Kids / Junior and Senior Youth", True),
    ("2027-08-07", None, "Summer 3: Water games & fellowship", "youth", "Kids / Junior", False),
    ("2027-08-14", None, "Back-to-school prayer & fellowship", "prayer", "Kids / Junior", False),
    ("2027-08-21", None, "Summer 4: Back-to-school fun day", "youth", "Kids / Junior", False),
    ("2027-09-03", "2027-09-06", "Three Churches Conference", "conference", "Senior Youth", True),
    ("2027-09-05", None, "Sunday School year kickoff", "bible", "Kids / Junior", False),
    ("2027-09-12", None, "Q3 joint church service", "service", "Kids / Junior and Senior Youth", False),
    ("2027-09-18", None, "Fall 1: Kids fellowship & games", "fellowship", "Kids / Junior", False),
    ("2027-09-25", None, "Youth community service & evangelism", "outreach", "Senior Youth", False),
    ("2027-09-26", None, "Parents & teachers meeting", "meeting", "Kids / Junior", False),
    ("2027-10-09", None, "Fall 2: Bible trivia & team competition", "bible", "Kids / Junior", False),
    ("2027-10-16", None, "Middle school leadership session", "youth", "Kids / Junior", False),
    ("2027-10-23", None, "Fall 3: Family fall festival", "fellowship", "Kids / Junior", False),
    ("2027-11-06", None, "Fall 4: Gratitude & service day", "outreach", "Kids / Junior", False),
    ("2027-11-13", None, "Youth mountain hike", "youth", "Senior Youth", False),
    ("2027-11-14", None, "Thanksgiving fellowship & reflection", "fellowship", "Kids / Junior", False),
    ("2027-11-14", None, "Youth Thanksgiving Event", "fellowship", "Senior Youth", False),
    ("2027-12-12", None, "Q4 joint church service", "service", "Kids / Junior and Senior Youth", False),
    ("2027-12-12", None, "Christmas fellowship", "fellowship", "Senior Youth", False),
    ("2027-12-19", None, "Christmas skit & celebration", "holiday", "Kids / Junior", False),
    ("2027-12-26", None, "Year-end recognition & celebration", "holiday", "Kids / Junior", False),
    ("2027-12-26", None, "Mentorship yearly review", "meeting", "Senior Youth", False),
    ("2027-12-31", None, "New Year’s Program", "holiday", "Senior Youth", False),
]

SECOND_SUNDAYS = ["2027-01-10", "2027-02-14", "2027-03-14", "2027-04-11", "2027-05-09", "2027-06-13", "2027-07-11", "2027-08-08", "2027-09-12", "2027-10-10", "2027-11-14", "2027-12-12"]
FOURTH_SUNDAYS = ["2027-01-24", "2027-02-28", "2027-03-28", "2027-04-25", "2027-05-23", "2027-06-27", "2027-07-25", "2027-08-22", "2027-09-26", "2027-10-24", "2027-11-28", "2027-12-26"]


def moment(value, hour=0, minute=0):
    return datetime.fromisoformat(value).replace(hour=hour, minute=minute, tzinfo=TZ)


def source_description(audience, tentative=False):
    text = f"{SOURCE} Audience: {audience}. Dates are proposed and subject to leadership approval."
    if tentative:
        text += " This activity is tentative and requires final confirmation."
    return text


def update_or_create(Event, ministry, old_by_day, start_date, end_date, title, kind, audience, tentative):
    candidates = old_by_day.get(start_date, [])
    event = candidates.pop(0) if candidates else None
    start = moment(start_date)
    if event is None:
        event = Event.objects.filter(ministry=ministry, title=title, start=start).first() or Event(ministry=ministry)
    event.title = title
    event.start = start
    event.end = moment(end_date) if end_date else None
    event.all_day = True
    event.kind = kind
    event.description = source_description(audience, tentative)
    event.repeat = "none"
    event.repeat_until = None
    event.is_public = False
    event.include_in_announcements = False
    event.save()


def seed_monthly_calendar(apps, schema_editor):
    Event = apps.get_model("events", "Event")
    Ministry = apps.get_model("ministries", "Ministry")
    ministry = Ministry.objects.filter(slug="youth-kids-ministry").first() or Ministry.objects.filter(name__icontains="youth").first()
    if not ministry:
        return

    old_by_day = {}
    old_events = Event.objects.filter(ministry=ministry, description__startswith=OLD_SOURCE, repeat="none").order_by("start", "pk")
    for event in old_events:
        old_by_day.setdefault(event.start.date().isoformat(), []).append(event)
    for entry in PROGRAM:
        update_or_create(Event, ministry, old_by_day, *entry)

    weekly = [
        ("Sunday School", "2027-01-03", 10, 30, 12, 30, "Kids / Junior"),
        ("Kids / Junior Bible Study", "2027-01-02", 18, 0, 20, 0, "Kids / Junior"),
        ("Senior Youth Bible Study", "2027-01-02", 17, 30, 19, 30, "Senior Youth"),
    ]
    for title, day, start_hour, start_minute, end_hour, end_minute, audience in weekly:
        if title == "Kids / Junior Bible Study":
            event = Event.objects.filter(ministry=ministry, title="Kids & Youth Bible Study", description__startswith=OLD_SOURCE).first()
        else:
            event = Event.objects.filter(ministry=ministry, title=title, start=moment(day, start_hour, start_minute)).first()
        event = event or Event(ministry=ministry)
        event.title = title
        event.start = moment(day, start_hour, start_minute)
        event.end = moment(day, end_hour, end_minute)
        event.all_day = False
        event.kind = "bible"
        event.description = source_description(audience)
        event.repeat = "weekly"
        event.repeat_until = datetime(2027, 12, 31, tzinfo=TZ).date()
        event.is_public = False
        event.include_in_announcements = False
        event.save()

    monthly = [
        (SECOND_SUNDAYS, "Senior Youth Men’s/Women’s Fellowship"),
        (FOURTH_SUNDAYS, "Senior Youth Collective Group Fellowship"),
    ]
    for dates, title in monthly:
        for day in dates:
            start = moment(day)
            event = Event.objects.filter(ministry=ministry, title=title, start=start).first() or Event(ministry=ministry)
            event.title = title
            event.start = start
            event.end = None
            event.all_day = True
            event.kind = "fellowship"
            event.description = source_description("Senior Youth")
            event.repeat = "none"
            event.repeat_until = None
            event.is_public = False
            event.include_in_announcements = False
            event.save()


class Migration(migrations.Migration):
    dependencies = [("events", "0011_event_program_schedule")]
    operations = [migrations.RunPython(seed_monthly_calendar, migrations.RunPython.noop)]
