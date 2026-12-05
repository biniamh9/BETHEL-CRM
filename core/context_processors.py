from django.conf import settings
from django.templatetags.static import static

from ministries.models import Ministry
from .models import HeroImage, SitePageContent
from .page_content import PAGE_DEFINITIONS, page_defaults


def church(request):
    return {"church": settings.CHURCH}


def public_navigation(request):
    """Supply the ministry submenu on every public page."""
    return {"navigation_ministries": Ministry.objects.filter(is_public=True).only("name", "slug", "color")}


def public_hero_images(request):
    """Make global hero slots available to every public template."""
    return {"hero_images": {item.placement: item for item in HeroImage.objects.filter(placement__in={
        "home_primary", "home_secondary", "home_story_wide", "home_story_tall", "home_watch",
        "about", "visit", "ministries", "activities",
        "events", "resources", "archive", "campaign", "about_pastor",
    })}}


def public_page_content(request):
    stored = {page.slug: page.content for page in SitePageContent.objects.all()}
    pages = {}
    for slug in PAGE_DEFINITIONS:
        pages[slug] = page_defaults(slug)
        pages[slug].update(stored.get(slug, {}))
    return {"page_content": pages}


def social_sharing(request):
    """Canonical social-preview defaults and shared-link donation context."""
    canonical_url = request.build_absolute_uri(request.path)
    return {
        "canonical_url": canonical_url,
        "default_social_image": request.build_absolute_uri(static("img/logo-full.png")),
        "arrived_via_share": request.GET.get("shared") == "1",
    }
