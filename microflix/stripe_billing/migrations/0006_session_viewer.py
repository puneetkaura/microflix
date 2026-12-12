from django.conf import settings
from django.db import migrations, models


def copy_viewers(apps, schema_editor):
    sessions = apps.get_model("stripe_billing", "ViewingSession")
    offers = apps.get_model("stripe_billing", "ViewingOffer")
    viewer_ids = offers.objects.filter(pk=models.OuterRef("offer_id")).values("user_id")
    sessions.objects.using(schema_editor.connection.alias).update(
        viewer_id=models.Subquery(viewer_ids),
    )


class Migration(migrations.Migration):
    dependencies = [
        ("stripe_billing", "0005_sandbox_viewing_receipts"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField(
            model_name="viewingsession",
            name="viewer",
            field=models.ForeignKey(
                to=settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True
            ),
        ),
        migrations.RunPython(copy_viewers, migrations.RunPython.noop),
    ]
