from django.conf import settings
from django.db import models


class Usuario(models.Model):
    class Rol(models.TextChoices):
        CLIENTE = "cliente", "Cliente"
        MAESTRO = "maestro", "Maestro"
        CURADOR = "curador", "Curador"
        ADMINISTRADOR = "administrador", "Administrador"
        ADMIN_COMERCIAL = "admin_comercial", "Administrador Comercial"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="perfil_altiro"
    )
    rol = models.CharField(max_length=20, choices=Rol.choices, default=Rol.CLIENTE)
    telefono = models.CharField(max_length=20, blank=True)
    comuna = models.CharField(max_length=100, blank=True)
    comuna_oficial = models.ForeignKey(
        "catalog.Comuna",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="usuarios",
    )
    activo = models.BooleanField(default=True)
    failed_login_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["user__last_name", "user__first_name"]

    def __str__(self):
        return f"{self.user.get_full_name() or self.user.username} ({self.get_rol_display()})"


class PasswordResetToken(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reset_tokens"
    )
    token = models.CharField(max_length=120, unique=True)
    expires_at = models.DateTimeField()
    used = models.BooleanField(default=False)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado_en"]

    def __str__(self):
        return f"Token recuperación {self.user.email}"


class AvisoSistema(models.Model):
    destinatario_rol = models.CharField(max_length=30, blank=True, default="")
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="avisos_sistema",
    )
    titulo = models.CharField(max_length=200)
    mensaje = models.TextField()
    leido = models.BooleanField(default=False)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado_en"]

    def __str__(self):
        return self.titulo
