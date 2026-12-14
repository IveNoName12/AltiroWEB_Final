from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="comuna",
            name="codigo_cut",
            field=models.CharField(blank=True, default="", max_length=10),
        ),
        migrations.AddField(
            model_name="servicio",
            name="requiere_sec",
            field=models.BooleanField(default=False),
        ),
    ]
