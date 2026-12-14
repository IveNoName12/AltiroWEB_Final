from django.conf import settings
from django.db import models

class EventoAuditoria(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="eventos_auditoria")
    accion = models.CharField(max_length=100)
    entidad = models.CharField(max_length=100)
    entidad_id = models.PositiveBigIntegerField(null=True, blank=True)
    datos = models.JSONField(default=dict, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-creado_en"]
