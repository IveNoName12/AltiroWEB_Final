from django.contrib import admin
from .models import EventoAuditoria
@admin.register(EventoAuditoria)
class EventoAuditoriaAdmin(admin.ModelAdmin):
    list_display = ("creado_en", "accion", "entidad", "actor")
    readonly_fields = ("creado_en",)
