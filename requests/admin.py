from django.contrib import admin
from .models import (
    Cotizacion,
    Evaluacion,
    HistorialPrecioOrden,
    MensajeSolicitud,
    Orden,
    ReclamoEvaluacion,
    Solicitud,
)

admin.site.register(Solicitud)
admin.site.register(Cotizacion)
admin.site.register(MensajeSolicitud)
admin.site.register(Orden)
admin.site.register(HistorialPrecioOrden)
admin.site.register(Evaluacion)
admin.site.register(ReclamoEvaluacion)
