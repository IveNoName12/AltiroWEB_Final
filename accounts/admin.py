from django.contrib import admin
from .models import AvisoSistema, PasswordResetToken, Usuario

admin.site.register(Usuario)
admin.site.register(PasswordResetToken)
admin.site.register(AvisoSistema)
