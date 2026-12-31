from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from ministries.models import Ministry
from ministries.models import GalleryAlbum
from events.models import Event

from .forms import MarketplaceListingForm, ResourceForm
from .models import MarketplaceListing, Resource


def public_resource_list(request):
    qs = Resource.objects.filter(is_public=True).select_related("ministry")
    category = request.GET.get("category", "")
    if category == Resource.Category.ARCHIVE:
        return redirect("public_resources:archive")
    if category:
        qs = qs.filter(category=category)
    return render(request, "resources/public_list.html", {
        "resources": qs, "categories": Resource.Category.choices, "category": category,
    })


def public_archive(request):
    """A lasting public record of completed special events and approved archive material."""
    today = date.today()
    past_events = list(Event.objects.filter(
        is_public=True, repeat=Event.Repeat.NONE, start__date__lt=today,
    ).select_related("ministry").order_by("-start"))
    past_albums = list(GalleryAlbum.objects.filter(
        is_public=True, event_date__lt=today,
    ).select_related("ministry").prefetch_related("photos"))

    # Connect a completed event to its photo story when an album was published
    # for the same day. Prefer the same ministry, while still supporting
    # church-wide events that have one unambiguous album for that date.
    for event in past_events:
        event_date = timezone.localtime(event.start).date()
        candidates = [album for album in past_albums if album.event_date == event_date]
        event.archive_album = next(
            (album for album in candidates if album.ministry_id == event.ministry_id),
            candidates[0] if len(candidates) == 1 else None,
        )
    return render(request, "resources/public_archive.html", {
        "past_events": past_events,
        "past_albums": past_albums,
        "archive_resources": Resource.objects.filter(
            is_public=True, category=Resource.Category.ARCHIVE,
        ).select_related("ministry"),
    })


def public_album_detail(request, slug):
    """Public, focused photo story for one approved gallery album."""
    album = get_object_or_404(
        GalleryAlbum.objects.select_related("ministry").prefetch_related("photos"),
        slug=slug,
        is_public=True,
    )
    return render(request, "resources/public_album_detail.html", {
        "album": album,
        "photos": album.photos.filter(is_public=True),
    })


def public_resource_open(request, pk):
    resource = get_object_or_404(Resource, pk=pk, is_public=True)
    if resource.url:
        return redirect(resource.url)
    if not resource.file:
        raise Http404
    try:
        return FileResponse(resource.file.open("rb"), as_attachment=request.GET.get("view") != "1",
                            filename=resource.filename)
    except NotImplementedError:
        return redirect(resource.file.url)


def public_marketplace(request):
    listings = MarketplaceListing.objects.filter(status=MarketplaceListing.Status.PUBLISHED).order_by("-created_at")
    today = timezone.localdate()
    listings = listings.filter(Q(expires_on__isnull=True) | Q(expires_on__gte=today))
    kind = request.GET.get("kind", "")
    if kind in MarketplaceListing.Kind.values:
        listings = listings.filter(kind=kind)
    return render(request, "resources/public_marketplace.html", {
        "listings": listings,
        "kinds": MarketplaceListing.Kind.choices,
        "kind": kind,
    })


@login_required
def resource_list(request):
    qs = Resource.visible_to(request.user)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(description__icontains=q))
    if request.GET.get("category"):
        qs = qs.filter(category=request.GET["category"])
    slug = request.GET.get("ministry", "")
    if slug == "church":
        qs = qs.filter(ministry=None)
    elif slug:
        qs = qs.filter(ministry__slug=slug)
    resources = list(qs)
    for r in resources:
        r.editable = r.can_edit(request.user)
    return render(request, "resources/list.html", {
        "resources": resources, "categories": Resource.Category.choices, "ministries": Ministry.objects.all(),
        "slug": slug, "can_add": request.user.is_leadership,
    })


def _get_visible(request, pk):
    resource = Resource.visible_to(request.user).filter(pk=pk).first()
    if resource is None:
        raise Http404
    return resource


@login_required
def download(request, pk):
    """Files are only served through this view, so permissions apply to downloads too."""
    resource = _get_visible(request, pk)
    if not resource.file:
        raise Http404
    try:
        return FileResponse(resource.file.open("rb"), as_attachment=request.GET.get("view") != "1",
                            filename=resource.filename)
    except NotImplementedError:  # remote storage (Supabase/S3) gives a signed URL instead
        return redirect(resource.file.url)


@login_required
def edit(request, pk=None):
    resource = get_object_or_404(Resource, pk=pk) if pk else None
    if resource and not resource.can_edit(request.user):
        raise PermissionDenied
    if not request.user.is_leadership:
        raise PermissionDenied
    initial = {}
    if not resource and request.GET.get("ministry"):
        initial["ministry"] = Ministry.objects.filter(slug=request.GET["ministry"]).first()
    form = ResourceForm(request.POST or None, request.FILES or None, instance=resource, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not obj.uploaded_by_id:
            obj.uploaded_by = request.user
        obj.save()
        messages.success(request, f"Saved “{obj.title}”.")
        return redirect("resources:list")
    return render(request, "resources/form.html", {"form": form, "resource": resource})


@login_required
def delete(request, pk):
    resource = get_object_or_404(Resource, pk=pk)
    if not resource.can_edit(request.user):
        raise PermissionDenied
    if request.method == "POST":
        if resource.file:
            resource.file.delete(save=False)
        resource.delete()
        messages.success(request, "Resource deleted.")
    return redirect("resources:list")


@login_required
def marketplace_list(request):
    if not request.user.is_leadership:
        raise PermissionDenied
    listings = MarketplaceListing.objects.select_related("created_by")
    return render(request, "resources/marketplace_list.html", {"listings": listings})


@login_required
def marketplace_edit(request, pk=None):
    if not request.user.is_leadership:
        raise PermissionDenied
    listing = get_object_or_404(MarketplaceListing, pk=pk) if pk else None
    if listing and not (request.user.is_church_admin or listing.created_by_id == request.user.pk):
        raise PermissionDenied
    old_image = listing.image if listing and listing.image else None
    form = MarketplaceListingForm(request.POST or None, request.FILES or None, instance=listing)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not obj.created_by_id:
            obj.created_by = request.user
        obj.save()
        if old_image and obj.image and old_image.name != obj.image.name:
            old_image.delete(save=False)
        messages.success(request, f"Saved marketplace listing: {obj.title}.")
        return redirect("resources:marketplace_list")
    return render(request, "resources/marketplace_form.html", {"form": form, "listing": listing})


@login_required
def marketplace_delete(request, pk):
    if not request.user.is_leadership:
        raise PermissionDenied
    listing = get_object_or_404(MarketplaceListing, pk=pk)
    if not (request.user.is_church_admin or listing.created_by_id == request.user.pk):
        raise PermissionDenied
    if request.method == "POST":
        if listing.image:
            listing.image.delete(save=False)
        listing.delete()
        messages.success(request, "Marketplace listing removed.")
    return redirect("resources:marketplace_list")
