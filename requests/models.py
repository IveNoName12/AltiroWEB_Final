from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Solicitud(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        ACEPTADA = "aceptada", "Aceptada"
        RECHAZADA = "rechazada", "Rechazada"
        CANCELADA = "cancelada", "Cancelada"
        VENCIDA = "vencida", "Vencida"
        EN_PROCESO = "en_proceso", "En proceso"
        PRECIO_PROPUESTO = "precio_propuesto", "Precio final propuesto"
        COMPLETADA = "completada", "Completada"

    cliente = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="solicitudes"
    )
    maestro = models.ForeignKey(
        "masters.PerfilMaestro",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="solicitudes_recibidas",
    )
    servicio = models.ForeignKey(
        "catalog.Servicio", on_delete=models.PROTECT, related_name="solicitudes"
    )
    comuna = models.ForeignKey(
        "catalog.Comuna", on_delete=models.PROTECT, related_name="solicitudes"
    )
    bloque = models.ForeignKey(
        "scheduling.BloqueDisponibilidad",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="solicitudes",
    )
    descripcion = models.TextField()
    direccion = models.CharField(max_length=255, blank=True, default="")
    precio_publicado = models.DecimalField(max_digits=10, decimal_places=0, default=0)
    modalidad_publicada = models.CharField(max_length=20, default="por_trabajo")
    fecha_limite_respuesta = models.DateTimeField(null=True, blank=True)
    motivo_cierre = models.TextField(blank=True, default="")
    estado = models.CharField(
        max_length=25, choices=Estado.choices, default=Estado.PENDIENTE
    )
    creada_en = models.DateTimeField(auto_now_add=True)
    actualizada_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-creada_en"]

    def __str__(self):
        return f"Solicitud #{self.pk} · {self.servicio.nombre}"


class Cotizacion(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        ACEPTADA = "aceptada", "Aceptada"
        RECHAZADA = "rechazada", "Rechazada"
        VENCIDA = "vencida", "Vencida"

    solicitud = models.ForeignKey(
        Solicitud, on_delete=models.CASCADE, related_name="cotizaciones"
    )
    maestro = models.ForeignKey(
        "masters.PerfilMaestro", on_delete=models.CASCADE, related_name="cotizaciones"
    )
    monto = models.DecimalField(
        max_digits=10, decimal_places=0, validators=[MinValueValidator(1)]
    )
    detalle = models.TextField(blank=True, default="")
    estado = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.PENDIENTE
    )
    vence_en = models.DateTimeField()
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creada_en"]


class MensajeSolicitud(models.Model):
    solicitud = models.ForeignKey(
        Solicitud, on_delete=models.CASCADE, related_name="mensajes"
    )
    autor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="mensajes_solicitud",
    )
    contenido = models.TextField()
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["creado_en"]


class Orden(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE_ACEPTACION = "pendiente_aceptacion", "Pendiente de aceptación"
        ACEPTADA = "aceptada", "Aceptada"
        EN_CURSO = "en_curso", "En curso"
        PRECIO_PROPUESTO = "precio_propuesto", "Precio final propuesto"
        PRECIO_OBJETADO = "precio_objetado", "Precio objetado"
        FINALIZADA = "finalizada", "Finalizada"
        CANCELADA = "cancelada", "Cancelada"

    solicitud = models.OneToOneField(
        Solicitud, on_delete=models.CASCADE, related_name="orden"
    )
    cliente = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="ordenes_cliente",
    )
    maestro = models.ForeignKey(
        "masters.PerfilMaestro",
        on_delete=models.CASCADE,
        related_name="ordenes_maestro",
    )
    bloque = models.ForeignKey(
        "scheduling.BloqueDisponibilidad",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ordenes",
    )
    monto = models.DecimalField(max_digits=10, decimal_places=0, default=0)
    precio_final_propuesto = models.DecimalField(
        max_digits=10, decimal_places=0, null=True, blank=True
    )
    precio_final_acordado = models.DecimalField(
        max_digits=10, decimal_places=0, null=True, blank=True
    )
    motivo_objecion = models.TextField(blank=True, default="")
    estado = models.CharField(
        max_length=30, choices=Estado.choices, default=Estado.ACEPTADA
    )
    creada_en = models.DateTimeField(auto_now_add=True)
    actualizada_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-creada_en"]

    def __str__(self):
        return f"Orden #{self.pk}"


class HistorialPrecioOrden(models.Model):
    orden = models.ForeignKey(
        Orden, on_delete=models.CASCADE, related_name="historial_precios"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    accion = models.CharField(max_length=50)
    monto = models.DecimalField(
        max_digits=10, decimal_places=0, null=True, blank=True
    )
    comentario = models.TextField(blank=True, default="")
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado_en"]


class Evaluacion(models.Model):
    orden = models.OneToOneField(
        Orden, on_delete=models.CASCADE, related_name="evaluacion"
    )
    cliente = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="evaluaciones_realizadas",
    )
    maestro = models.ForeignKey(
        "masters.PerfilMaestro",
        on_delete=models.CASCADE,
        related_name="evaluaciones",
    )
    nota = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    comentario = models.TextField(blank=True, default="")
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creada_en"]


class ReclamoEvaluacion(models.Model):
    evaluacion = models.ForeignKey(
        Evaluacion, on_delete=models.CASCADE, related_name="reclamos"
    )
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    motivo = models.TextField()
    resuelto = models.BooleanField(default=False)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado_en"]
