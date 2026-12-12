from django import forms
from django.contrib import admin

from .models import ViewingOffer


class OfferForm(forms.ModelForm):
    free_seconds_remaining = forms.IntegerField(
        min_value=0, max_value=2_147_483, show_hidden_initial=True,
    )

    class Meta:
        model = ViewingOffer
        fields = ("free_seconds_remaining", "paid_playback")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["free_seconds_remaining"] = self.instance.remaining_ms // 1000


@admin.register(ViewingOffer)
class ViewingOfferAdmin(admin.ModelAdmin):
    form = OfferForm
    list_display = ("user", "time_left", "paid_playback")
    readonly_fields = ("user", "top_up")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        # Update only edited fields, preserving concurrent playback deductions.
        updates = {}
        if "free_seconds_remaining" in form.changed_data:
            updates["remaining_ms"] = form.cleaned_data["free_seconds_remaining"] * 1000
        if "paid_playback" in form.changed_data:
            updates["paid_playback"] = obj.paid_playback
        if updates:
            ViewingOffer.objects.filter(pk=obj.pk).update(**updates)
