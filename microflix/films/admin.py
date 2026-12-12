from django.contrib import admin

from .models import Film


@admin.register(Film)
class FilmAdmin(admin.ModelAdmin):
    list_display = ("title", "uploader", "published")
    readonly_fields = ("uploader",)
    prepopulated_fields = {"slug": ("title",)}

    def save_model(self, request, obj, form, change):
        if not obj.uploader_id:
            obj.uploader = request.user
        super().save_model(request, obj, form, change)
