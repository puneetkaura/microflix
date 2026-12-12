from django.contrib import admin

from .models import ViewerCardSetup


@admin.register(ViewerCardSetup)
class ViewerCardSetupAdmin(admin.ModelAdmin):
    list_display = ("viewer", "card_saved")
    readonly_fields = ("viewer", "card_saved")
    fields = readonly_fields
    actions = ("reset_demo",)

    @admin.display(boolean=True, description="Card saved")
    def card_saved(self, obj):
        return bool(obj.payment_method_id)

    @admin.action(description="Reset sandbox card setup", permissions=["change"])
    def reset_demo(self, request, queryset):
        count = 0
        for setup in queryset.select_for_update():
            setup.reset()
            count += 1
        self.message_user(request, f"Card setup reset for {count} sandbox viewer(s).")

    def has_add_permission(self, request):
        return False
