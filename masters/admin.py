from django.contrib import admin
from .models import Licencia, MaestroServicio, PerfilMaestro

admin.site.register(PerfilMaestro)
admin.site.register(Licencia)
admin.site.register(MaestroServicio)
