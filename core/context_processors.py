from core.models import CorreoBuzon
from masters.models import PerfilMaestro


def _resolver_nav_rol(user) -> str:
    if user is None or not user.is_authenticated:
        return ""
    rol = ""
    try:
        rol = user.perfil_altiro.rol
    except Exception:
        rol = ""

    if rol in ("curador", "administrador", "admin_comercial"):
        return rol
    if getattr(user, "is_superuser", False):
        return "administrador"

    if PerfilMaestro.objects.filter(
        usuario=user,
        estado_curaduria=PerfilMaestro.Estado.APROBADO,
        activo=True,
    ).exists():
        return "maestro"

    return rol or "cliente"


def mail_context(request):
    user = getattr(request, "user", None)
    url_name = ""
    if getattr(request, "resolver_match", None):
        url_name = request.resolver_match.url_name or ""

    if user is not None and user.is_authenticated:
        count = (
            CorreoBuzon.objects.filter(destinatario__iexact=user.email).count()
            if user.email
            else 0
        )
        return {
            "mail_count": count,
            "nav_rol": _resolver_nav_rol(user),
            "nav_url_name": url_name,
        }
    return {"mail_count": 0, "nav_rol": "", "nav_url_name": url_name}
