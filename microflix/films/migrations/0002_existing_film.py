from django.conf import settings
from django.db import migrations


def migrate_existing_film(apps, schema_editor):
    using = schema_editor.connection.alias
    user = apps.get_model(settings.AUTH_USER_MODEL)
    uploader_id = (
        user.objects.using(using)
        .filter(username="microflix", is_superuser=True)
        .values_list("pk", flat=True)
        .first()
    )
    apps.get_model("films", "Film").objects.using(using).get_or_create(
        slug="dummy-movie-1",
        defaults={
            "title": "Dummy Movie 1",
            "duration_seconds": 15,
            "published": True,
            "uploader_id": uploader_id,
        },
    )


class Migration(migrations.Migration):
    dependencies = [("films", "0001_initial")]
    operations = [
        migrations.RunPython(migrate_existing_film, migrations.RunPython.noop)
    ]
