from django.contrib import admin

from .models import MarketplaceListing, Resource


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ("title", "category", "ministry", "audience", "uploaded_by", "created_at")
    list_filter = ("category", "audience", "ministry")
    search_fields = ("title", "description")


@admin.register(MarketplaceListing)
class MarketplaceListingAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "status", "contact_name", "expires_on", "created_at")
    list_filter = ("kind", "status")
    search_fields = ("title", "description", "contact_name", "contact_email", "contact_phone")
