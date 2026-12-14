from django.core.validators import MinValueValidator
from django.db import models


class Comuna(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    region = models.CharField(max_length=100, default="Biobío")
    codigo_cut = models.CharField(max_length=10, blank=True, default="")
    activa = models.BooleanField(default=True)

    def __str__(self):
        return self.nombre


class Servicio(models.Model):
    nombre = models.CharField(max_length=120, unique=True)
    descripcion = models.TextField(blank=True)
    tarifa_referencial = models.DecimalField(
        max_digits=10, decimal_places=0, validators=[MinValueValidator(0)]
    )
    requiere_sec = models.BooleanField(default=False)
    activo = models.BooleanField(default=True)
    comunas = models.ManyToManyField(Comuna, related_name="servicios", blank=True)

    def __str__(self):
        return self.nombre
