import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0002_comuna_codigo_cut_servicio_requiere_sec"),
        ("masters", "0003_perfilmaestro_motivo_curaduria"),
    ]

    operations = [
        migrations.AlterField(
            model_name="perfilmaestro",
            name="estado_curaduria",
            field=models.CharField(
                choices=[
                    ("pendiente", "Pendiente"),
                    ("observado", "Observado"),
                    ("aprobado", "Aprobado"),
                    ("rechazado", "Rechazado"),
                    ("suspendido", "Suspendido"),
                ],
                default="pendiente",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="perfilmaestro",
            name="rut",
            field=models.CharField(blank=True, max_length=15, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="perfilmaestro",
            name="certificado_antecedentes",
            field=models.FileField(blank=True, null=True, upload_to="private/docs/"),
        ),
        migrations.AddField(
            model_name="perfilmaestro",
            name="antecedentes_vence_el",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="perfilmaestro",
            name="aviso_antecedentes_enviado",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="perfilmaestro",
            name="comunas",
            field=models.ManyToManyField(
                blank=True, related_name="maestros", to="catalog.comuna"
            ),
        ),
        migrations.AddField(
            model_name="licencia",
            name="clase",
            field=models.CharField(blank=True, default="", max_length=30),
        ),
        migrations.AddField(
            model_name="licencia",
            name="aviso_30_enviado",
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name="MaestroServicio",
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
                (
                    "precio",
                    models.DecimalField(
                        decimal_places=0,
                        max_digits=10,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "modalidad",
                    models.CharField(
                        choices=[
                            ("por_trabajo", "Por trabajo"),
                            ("por_hora", "Por hora"),
                        ],
                        default="por_trabajo",
                        max_length=20,
                    ),
                ),
                ("activo", models.BooleanField(default=True)),
                ("creado_en", models.DateTimeField(auto_now_add=True)),
                (
                    "maestro",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="servicios_ofrecidos",
                        to="masters.perfilmaestro",
                    ),
                ),
                (
                    "servicio",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="maestros_ofrecen",
                        to="catalog.servicio",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("maestro", "servicio"), name="uq_maestro_servicio"
                    )
                ],
            },
        ),
    ]
