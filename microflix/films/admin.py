from django.contrib import admin

from .models import Category
from .models import Film

admin.site.register(Category)


@admin.register(Film)
class FilmAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "genre",
        "uploader",
        "is_trending",
        "is_premium",
        "published",
        "cents_per_second",
        "base_rating",
    )
    list_filter = ("genre", "is_trending", "is_premium", "categories", "published")
    list_editable = ("genre", "is_trending", "is_premium")
    filter_horizontal = ("categories",)
    readonly_fields = ("uploader",)
    prepopulated_fields = {"slug": ("title",)}

    def save_model(self, request, obj, form, change):
        if not obj.uploader_id:
            obj.uploader = request.user
        super().save_model(request, obj, form, change)
