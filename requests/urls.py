from django.urls import path

from scheduling import views as scheduling_views

from . import views

app_name = "requests"

urlpatterns = [
    path("", views.mis_solicitudes, name="mis_solicitudes"),
    path("nueva/", views.crear_solicitud, name="crear_solicitud"),
    path("chat/", views.chat_panel, name="chat_panel"),
    path("chat/resumen/", views.chat_resumen_json, name="chat_resumen_json"),
    path("chat/<int:solicitud_id>/", views.chat_panel, name="chat_solicitud"),
    path("ordenes/", views.mis_ordenes, name="mis_ordenes"),
    path("maestro/", views.cotizaciones_maestro, name="cotizaciones_maestro"),
    path("pendientes-maestro/", views.pendientes_maestro_json, name="pendientes_maestro_json"),
    path("disponibilidad/", scheduling_views.disponibilidad_maestro, name="disponibilidad_maestro"),
    path("disponibilidad/agenda-semanal/", scheduling_views.agenda_semanal, name="agenda_semanal"),
    path("<int:solicitud_id>/", views.detalle_solicitud, name="detalle_solicitud"),
    path("<int:solicitud_id>/responder/<str:accion>/", views.responder_solicitud, name="responder_solicitud"),
    path("<int:solicitud_id>/cancelar/", views.cancelar_solicitud, name="cancelar_solicitud"),
    path("<int:solicitud_id>/mensaje/", views.enviar_mensaje, name="enviar_mensaje"),
    path("<int:solicitud_id>/mensajes/", views.mensajes_json, name="mensajes_json"),
    path("ordenes/<int:orden_id>/precio-final/", views.proponer_precio_final, name="proponer_precio_final"),
    path("ordenes/<int:orden_id>/precio-final/<str:decision>/", views.resolver_precio_final, name="resolver_precio_final"),
    path("ordenes/<int:orden_id>/evaluar/", views.evaluar_orden, name="evaluar_orden"),
]
