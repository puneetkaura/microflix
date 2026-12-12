from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("stripe_billing", "0006_session_viewer")]
    operations = [
        migrations.AlterField(
            model_name="viewingsession",
            name="viewer",
            field=models.ForeignKey(
                to=settings.AUTH_USER_MODEL, on_delete=models.CASCADE
            ),
        ),
        migrations.RenameField("viewingsession", "charged_cents", "usage_cents"),
        migrations.RenameField("viewingsession", "paid_ms", "billable_ms"),
        migrations.RemoveField("viewingsession", "balance_after_cents"),
        migrations.RemoveField("viewingsession", "offer"),
        migrations.DeleteModel("ViewingOffer"),
        migrations.DeleteModel("TopUp"),
        # Deleted deposits and grants cannot be reconstructed by reversing the schema.
        migrations.RunPython(migrations.RunPython.noop),
    ]
