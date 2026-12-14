from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from catalog.models import Comuna, Servicio
from core.models import CorreoBuzon


def home(request):
    comunas = Comuna.objects.filter(activa=True).order_by("nombre")
    servicios = Servicio.objects.filter(activo=True).order_by("nombre")
    return render(
        request,
        "core/home.html",
        {
            "comunas": comunas,
            "servicios": servicios,
        },
    )


@login_required
def buzon_correos(request):
    email_usuario = (request.user.email or "").strip()
    correos = (
        CorreoBuzon.objects.filter(destinatario__iexact=email_usuario).order_by(
            "-enviado_en"
        )
        if email_usuario
        else CorreoBuzon.objects.none()
    )
    return render(
        request,
        "core/buzon.html",
        {
            "correos": correos,
            "email_usuario": email_usuario,
        },
    )


def error_404_view(request, exception):
    return render(
        request,
        "core/404.html",
        context={"ruta_solicitada": request.path},
        status=404,
    )


def error_403_view(request, exception=None):
    return render(
        request,
        "core/403.html",
        context={"ruta_solicitada": request.path},
        status=403,
    )