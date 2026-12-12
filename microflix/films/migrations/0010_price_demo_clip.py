from django.db import migrations


def price_demo_clip(apps, schema_editor):
    films = apps.get_model("films", "Film").objects
    films = films.using(schema_editor.connection.alias)
    films.filter(slug="dummy-movie-1").update(cents_per_second=100)


class Migration(migrations.Migration):
    dependencies = [("films", "0009_premium_film_ribbon")]
    operations = [migrations.RunPython(price_demo_clip, migrations.RunPython.noop)]
