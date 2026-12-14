from django.db import models


class CorreoBuzon(models.Model):
    evento = models.CharField(max_length=80)
    destinatario = models.EmailField()
    asunto = models.CharField(max_length=255)
    cuerpo_texto = models.TextField()
    cuerpo_html = models.TextField(blank=True, default="")
    adjuntos_count = models.PositiveIntegerField(default=0)
    enviado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-enviado_en"]

    def __str__(self):
        return f"[{self.evento}] {self.destinatario} · {self.asunto}"


class NotificacionComuna(models.Model):
    email = models.EmailField()
    comuna = models.ForeignKey(
        "catalog.Comuna", on_delete=models.CASCADE, related_name="suscripciones"
    )
    servicio_interes = models.CharField(max_length=120, blank=True, default="")
    notificado = models.BooleanField(default=False)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado_en"]
        constraints = [
            models.UniqueConstraint(
                fields=["email", "comuna", "servicio_interes"],
                name="uq_notif_comuna",
            )
        ]

    def __str__(self):
        return f"{self.email} · {self.comuna.nombre}"
