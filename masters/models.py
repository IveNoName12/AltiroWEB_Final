from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from masters.utils import texto_requiere_sec


class PerfilMaestro(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        OBSERVADO = "observado", "Observado"
        APROBADO = "aprobado", "Aprobado"
        RECHAZADO = "rechazado", "Rechazado"
        SUSPENDIDO = "suspendido", "Suspendido"

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="perfil_maestro"
    )
    rut = models.CharField(max_length=15, unique=True, null=True, blank=True)
    especialidad = models.CharField(max_length=120)
    descripcion = models.TextField(blank=True)
    tarifa_base = models.DecimalField(
        max_digits=10, decimal_places=0, validators=[MinValueValidator(0)]
    )
    foto_carnet = models.ImageField(upload_to="private/carnets/", null=True, blank=True)
    certificado_antecedentes = models.FileField(
        upload_to="private/docs/", null=True, blank=True
    )
    antecedentes_vence_el = models.DateField(null=True, blank=True)
    aviso_antecedentes_enviado = models.BooleanField(default=False)
    motivo_curaduria = models.TextField(blank=True)
    estado_curaduria = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.PENDIENTE
    )
    comunas = models.ManyToManyField("catalog.Comuna", related_name="maestros", blank=True)
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    def requiere_sec(self):
        if texto_requiere_sec(self.especialidad):
            return True
        return any(
            ms.servicio.requiere_sec or texto_requiere_sec(ms.servicio.nombre)
            for ms in self.servicios_ofrecidos.filter(activo=True).select_related("servicio")
        )

    def sec_vigente(self):
        return (
            self.licencias.filter(
                tipo=Licencia.Tipo.SEC,
                vigente=True,
                vence_el__gte=timezone.localdate(),
            )
            .order_by("-vence_el")
            .first()
        )

    def tiene_sec_vigente(self):
        return self.licencias.filter(
            tipo=Licencia.Tipo.SEC,
            vigente=True,
            vence_el__gte=timezone.localdate(),
        ).exists()

    def tiene_antecedentes_vigentes(self):
        if not self.antecedentes_vence_el:
            return True
        return self.antecedentes_vence_el >= timezone.localdate()

    def servicios_visibles(self):
        qs = self.servicios_ofrecidos.filter(activo=True, servicio__activo=True).select_related(
            "servicio"
        )
        if self.tiene_sec_vigente():
            return qs
        ids_validos = [
            ms.pk
            for ms in qs
            if not (ms.servicio.requiere_sec or texto_requiere_sec(ms.servicio.nombre))
        ]
        return qs.filter(pk__in=ids_validos)

    @property
    def esta_habilitado(self):
        if not (self.activo and self.estado_curaduria == self.Estado.APROBADO):
            return False
        if not self.tiene_antecedentes_vigentes():
            return False
        if self.requiere_sec():
            return self.tiene_sec_vigente()
        return True

    def __str__(self):
        return self.usuario.get_full_name() or self.usuario.username


class Licencia(models.Model):
    class Tipo(models.TextChoices):
        SEC = "sec", "Licencia SEC"
        OTRA = "otra", "Otra acreditación"

    maestro = models.ForeignKey(
        PerfilMaestro, on_delete=models.CASCADE, related_name="licencias"
    )
    tipo = models.CharField(max_length=20, choices=Tipo.choices, default=Tipo.SEC)
    clase = models.CharField(max_length=30, blank=True, default="")
    numero = models.CharField(max_length=80)
    vence_el = models.DateField()
    archivo = models.FileField(upload_to="private/licencias/", blank=True)
    vigente = models.BooleanField(default=True)
    aviso_30_enviado = models.BooleanField(default=False)
    verificada_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["maestro", "tipo", "numero"],
                name="uq_licencia_maestro_tipo_numero",
            )
        ]

    @property
    def esta_vigente(self):
        return self.vigente and self.vence_el >= timezone.localdate()

    def __str__(self):
        clase_txt = f" ({self.clase})" if self.clase else ""
        return f"{self.get_tipo_display()}{clase_txt} {self.numero}"


class MaestroServicio(models.Model):
    class Modalidad(models.TextChoices):
        POR_TRABAJO = "por_trabajo", "Por trabajo"
        POR_HORA = "por_hora", "Por hora"

    maestro = models.ForeignKey(
        PerfilMaestro, on_delete=models.CASCADE, related_name="servicios_ofrecidos"
    )
    servicio = models.ForeignKey(
        "catalog.Servicio", on_delete=models.CASCADE, related_name="maestros_ofrecen"
    )
    precio = models.DecimalField(
        max_digits=10, decimal_places=0, validators=[MinValueValidator(1)]
    )
    modalidad = models.CharField(
        max_length=20, choices=Modalidad.choices, default=Modalidad.POR_TRABAJO
    )
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["maestro", "servicio"], name="uq_maestro_servicio"
            )
        ]

    def __str__(self):
        return f"{self.maestro} · {self.servicio.nombre} (${self.precio})"
