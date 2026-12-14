import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Agrega la agenda semanal recurrente y el índice de bloques libres.

    Consolida en una sola migración las tres migraciones del proyecto de
    origen (0002 DisponibilidadSemanal, 0003 restricción por intervalo,
    0004 índice), de modo que depende solo de esquemas que existen aquí.
    """

    dependencies = [
        ("masters", "0001_initial"),
        ("scheduling", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="DisponibilidadSemanal",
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
                    "dia_semana",
                    models.PositiveSmallIntegerField(
                        choices=[
                            (0, "Lunes"),
                            (1, "Martes"),
                            (2, "Miércoles"),
                            (3, "Jueves"),
                            (4, "Viernes"),
                            (5, "Sábado"),
                            (6, "Domingo"),
                        ]
                    ),
                ),
                ("hora_inicio", models.TimeField()),
                ("hora_fin", models.TimeField()),
                ("activa", models.BooleanField(default=True)),
                (
                    "maestro",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="disponibilidades_semanales",
                        to="masters.perfilmaestro",
                    ),
                ),
            ],
            options={
                "ordering": ["dia_semana", "hora_inicio"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("maestro", "dia_semana", "hora_inicio", "hora_fin"),
                        name="uq_agenda_maestro_intervalo",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("hora_fin__gt", models.F("hora_inicio"))),
                        name="ck_agenda_fin_mayor_inicio",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("dia_semana__gte", 0), ("dia_semana__lte", 6)
                        ),
                        name="ck_agenda_dia_valido",
                    ),
                ],
            },
        ),
        migrations.AddIndex(
            model_name="bloquedisponibilidad",
            index=models.Index(
                fields=["maestro", "reservado", "inicio"],
                name="idx_bloque_maestro_libre",
            ),
        ),
    ]
