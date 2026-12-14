import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("catalog", "0002_comuna_codigo_cut_servicio_requiere_sec"),
    ]

    operations = [
        migrations.CreateModel(
            name="CorreoBuzon",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("evento", models.CharField(max_length=80)),
                ("destinatario", models.EmailField(max_length=254)),
                ("asunto", models.CharField(max_length=255)),
                ("cuerpo_texto", models.TextField()),
                ("cuerpo_html", models.TextField(blank=True, default="")),
                ("adjuntos_count", models.PositiveIntegerField(default=0)),
                ("enviado_en", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "ordering": ["-enviado_en"],
            },
        ),
        migrations.CreateModel(
            name="NotificacionComuna",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("email", models.EmailField(max_length=254)),
                (
                    "servicio_interes",
                    models.CharField(blank=True, default="", max_length=120),
                ),
                ("notificado", models.BooleanField(default=False)),
                ("creado_en", models.DateTimeField(auto_now_add=True)),
                (
                    "comuna",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="suscripciones",
                        to="catalog.comuna",
                    ),
                ),
            ],
            options={
                "ordering": ["-creado_en"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("email", "comuna", "servicio_interes"),
                        name="uq_notif_comuna",
                    )
                ],
            },
        ),
    ]
