"""Human-reviewed response drafts for ministry inquiries.

Drafts use approved portal content instead of inventing facts. Returning an
editable draft and sending it are intentionally separate actions.
"""

from datetime import date, timedelta

from django.urls import reverse


def _absolute(request, view_name, *args):
    return request.build_absolute_uri(reverse(view_name, args=args))


def prepare_inquiry_response(request, inquiry):
    from events.models import Event

    ministry = inquiry.ministry
    first_name = inquiry.name.split()[0] if inquiry.name.strip() else "there"
    searchable = " ".join(filter(None, [inquiry.message, inquiry.area_interest, ministry.name])).lower()

    subject = f"Re: Your message to {ministry.name}"
    paragraphs = [
        f"Hello {first_name},",
        f"Thank you for contacting {ministry.name}. We appreciate your interest and are glad you reached out.",
    ]

    approved_details = []
    if ministry.regular_activities:
        approved_details.append(ministry.regular_activities.strip())
    if ministry.participation:
        approved_details.append(ministry.participation.strip())
    if approved_details:
        paragraphs.append("\n\n".join(approved_details))

    today = date.today()
    upcoming = Event.occurrences_between(
        today, today + timedelta(days=120), ministry.events.filter(is_public=True)
    )[:3]
    if upcoming:
        event_lines = ["Upcoming opportunities:"]
        for occurrence in upcoming:
            event = occurrence.event
            when = occurrence.start.strftime("%A, %B %d at %I:%M %p").replace(" 0", " ")
            event_url = _absolute(request, "events:public_detail", event.pk)
            event_lines.append(f"- {event.title} — {when}\n  {event_url}")
            if event.meeting_link:
                event_lines.append(f"  Join online: {event.meeting_link}")
            elif event.livestream_link:
                event_lines.append(f"  Watch online: {event.livestream_link}")
        paragraphs.append("\n".join(event_lines))

    links = [("Learn more about this ministry", _absolute(request, "public_ministries:detail", ministry.slug))]
    if any(word in searchable for word in ("meet", "schedule", "when", "event", "study", "join", "fellowship")):
        links.append(("View the church calendar", _absolute(request, "events:public")))
    if any(word in searchable for word in ("teaching", "resource", "pdf", "sermon", "faith")):
        links.append(("Explore church resources", _absolute(request, "public_resources:list")))
    if any(word in searchable for word in ("donat", "give", "building fund", "support")):
        links.append(("Support the church", _absolute(request, "fundraising:give")))
    if any(word in searchable for word in ("visit", "location", "address", "sunday", "worship")):
        links.append(("Plan a visit", _absolute(request, "core:visit")))

    paragraphs.extend([
        "\n".join(["Helpful links:"] + [f"- {label}: {url}" for label, url in links]),
        "Please reply to this email if you have any questions or would like someone from our team to follow up with you.",
        f"With gratitude,\n{ministry.name}\nBethel Eritrean Church",
    ])
    return {"subject": subject, "message": "\n\n".join(paragraphs)}
