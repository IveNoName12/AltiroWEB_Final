from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

class BloqueDisponibilidad(models.Model):
    maestro = models.ForeignKey("masters.PerfilMaestro", on_delete=models.CASCADE, related_name="bloques")
    inicio = models.DateTimeField()
    fin = models.DateTimeField()
    reservado = models.BooleanField(default=False)
    class Meta:
        ordering = ["inicio"]
        constraints = [models.CheckConstraint(condition=models.Q(fin__gt=models.F("inicio")), name="ck_bloque_fin_mayor_inicio"), models.UniqueConstraint(fields=["maestro", "inicio", "fin"], name="uq_bloque_maestro_horario")]
        indexes = [
            models.Index(
                fields=["maestro", "reservado", "inicio"],
                name="idx_bloque_maestro_libre",
            ),
        ]
    def clean(self):
        if self.fin <= self.inicio: raise ValidationError("El fin debe ser posterior al inicio.")
    def __str__(self): return f"{self.maestro} · {self.inicio:%d-%m-%Y %H:%M}"


class DisponibilidadSemanal(models.Model):
    class Dia(models.IntegerChoices):
        LUNES = 0, "Lunes"
        MARTES = 1, "Martes"
        MIERCOLES = 2, "Miércoles"
        JUEVES = 3, "Jueves"
        VIERNES = 4, "Viernes"
        SABADO = 5, "Sábado"
        DOMINGO = 6, "Domingo"

    maestro = models.ForeignKey(
        "masters.PerfilMaestro",
        on_delete=models.CASCADE,
        related_name="disponibilidades_semanales",
    )
    dia_semana = models.PositiveSmallIntegerField(choices=Dia.choices)
    hora_inicio = models.TimeField()
    hora_fin = models.TimeField()
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ["dia_semana", "hora_inicio"]
        constraints = [
            models.UniqueConstraint(
                fields=["maestro", "dia_semana", "hora_inicio", "hora_fin"],
                name="uq_agenda_maestro_intervalo",
            ),
            models.CheckConstraint(
                condition=models.Q(hora_fin__gt=models.F("hora_inicio")),
                name="ck_agenda_fin_mayor_inicio",
            ),
            models.CheckConstraint(
                condition=models.Q(dia_semana__gte=0, dia_semana__lte=6),
                name="ck_agenda_dia_valido",
            ),
        ]

    def clean(self):
        super().clean()
        if self.hora_inicio and self.hora_fin and self.hora_fin <= self.hora_inicio:
            raise ValidationError(
                "La hora de término debe ser posterior a la hora de inicio."
            )

    def __str__(self):
        return (
            f"{self.maestro} · {self.get_dia_semana_display()} "
            f"{self.hora_inicio:%H:%M}-{self.hora_fin:%H:%M}"
        )
