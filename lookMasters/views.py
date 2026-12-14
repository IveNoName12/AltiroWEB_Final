from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.db.models import Avg, Count, Min, Q
from django.db.models.functions import Coalesce
from django.shortcuts import redirect, render
from django.utils import timezone

from catalog.models import Comuna, Servicio
from core.models import NotificacionComuna
from masters.models import PerfilMaestro
from masters.utils import texto_requiere_sec
from scheduling.models import BloqueDisponibilidad


def _rango_dia_chile(fecha_str: str):
    try:
        fecha = date.fromisoformat(fecha_str)
    except ValueError:
        return None
    tz_cl = ZoneInfo("America/Santiago")
    inicio = datetime.combine(fecha, time.min, tzinfo=tz_cl)
    fin = datetime.combine(fecha, time.max, tzinfo=tz_cl)
    return inicio, fin


def procesar_notificacion_comuna(request, redirect_name="masters"):
    email = (request.POST.get("email") or "").strip().lower()
    comuna_id = request.POST.get("comuna_notif")
    oficio_notif = (request.POST.get("oficio_notif") or "").strip()
    comuna_obj = Comuna.objects.filter(pk=comuna_id, activa=True).first()
    if email and comuna_obj:
        NotificacionComuna.objects.get_or_create(
            email=email,
            comuna=comuna_obj,
            servicio_interes=oficio_notif,
        )
        messages.success(
            request,
            f"Te avisaremos a {email} cuando haya maestros disponibles en {comuna_obj.nombre}.",
        )
    else:
        messages.error(request, "Ingresa un correo y una comuna válidos.")
    return redirect(redirect_name)


def construir_contexto_busqueda_maestros(request):
    oficio_query = (
        request.GET.get("oficio") or request.GET.get("servicio") or request.GET.get("q") or ""
    ).strip()
    comuna_param = (request.GET.get("comuna") or "").strip()
    fecha_str = (request.GET.get("horario") or "").strip()
    orden = (request.GET.get("orden") or "evaluados").strip().lower()

    hoy = timezone.localdate()
    ahora = timezone.now()

    qs = (
        PerfilMaestro.objects.filter(
            activo=True,
            estado_curaduria=PerfilMaestro.Estado.APROBADO,
        )
        .filter(Q(antecedentes_vence_el__isnull=True) | Q(antecedentes_vence_el__gte=hoy))
        .select_related("usuario")
        .prefetch_related(
            "comunas", "licencias", "servicios_ofrecidos__servicio", "bloques"
        )
        .annotate(
            promedio_nota=Coalesce(Avg("evaluaciones__nota"), 0.0),
            total_evaluaciones=Count("evaluaciones", distinct=True),
            precio_minimo=Coalesce(
                Min(
                    "servicios_ofrecidos__precio",
                    filter=Q(servicios_ofrecidos__activo=True),
                ),
                "tarifa_base",
            ),
        )
    )

    if oficio_query:
        qs = qs.filter(
            Q(especialidad__icontains=oficio_query)
            | Q(
                servicios_ofrecidos__activo=True,
                servicios_ofrecidos__servicio__nombre__icontains=oficio_query,
            )
        )

    comuna_obj = None
    if comuna_param:
        if comuna_param.isdigit():
            comuna_obj = Comuna.objects.filter(pk=int(comuna_param), activa=True).first()
            if comuna_obj:
                qs = qs.filter(comunas__id=comuna_obj.pk)
            else:
                qs = qs.none()
        else:
            comuna_obj = Comuna.objects.filter(
                nombre__iexact=comuna_param, activa=True
            ).first()
            qs = qs.filter(comunas__nombre__iexact=comuna_param)

    rango_fecha = _rango_dia_chile(fecha_str) if fecha_str else None
    if fecha_str:
        if not rango_fecha:
            qs = qs.none()
        else:
            dia_inicio, dia_fin = rango_fecha
            qs = qs.filter(
                bloques__reservado=False,
                bloques__inicio__gte=max(dia_inicio, ahora),
                bloques__inicio__lte=dia_fin,
            )

    if orden == "precio":
        criterio_orden = "Ordenados por menor precio de servicio / visita"
        qs = qs.distinct().order_by("precio_minimo", "-id")
    elif orden == "recientes":
        criterio_orden = "Ordenados por incorporación más reciente"
        qs = qs.distinct().order_by("-id")
    else:
        orden = "evaluados"
        criterio_orden = "Ordenados por mejor evaluación promedio"
        qs = qs.distinct().order_by("-promedio_nota", "-total_evaluaciones", "-id")

    maestros = []
    oficio_pide_sec = texto_requiere_sec(oficio_query)
    for m in qs:
        if oficio_pide_sec and not m.tiene_sec_vigente():
            continue
        if m.requiere_sec() and not m.tiene_sec_vigente() and not oficio_query:
            if not m.servicios_visibles().exists() and texto_requiere_sec(m.especialidad):
                continue
        maestros.append(m)

    sugerencias_otra_comuna = []
    sugerencias_otro_horario = []
    if not maestros:
        if comuna_obj or oficio_query:
            alt_comuna_qs = PerfilMaestro.objects.filter(
                activo=True,
                estado_curaduria=PerfilMaestro.Estado.APROBADO,
            ).select_related("usuario").prefetch_related("comunas")
            if oficio_query:
                alt_comuna_qs = alt_comuna_qs.filter(
                    Q(especialidad__icontains=oficio_query)
                    | Q(servicios_ofrecidos__servicio__nombre__icontains=oficio_query)
                )
            if comuna_obj:
                alt_comuna_qs = alt_comuna_qs.exclude(comunas__id=comuna_obj.pk)
            sugerencias_otra_comuna = list(alt_comuna_qs.distinct()[:4])

        if fecha_str:
            alt_horario_qs = (
                BloqueDisponibilidad.objects.filter(
                    reservado=False,
                    inicio__gte=ahora,
                    maestro__activo=True,
                    maestro__estado_curaduria=PerfilMaestro.Estado.APROBADO,
                )
                .select_related("maestro", "maestro__usuario")
                .order_by("inicio")
            )
            if oficio_query:
                alt_horario_qs = alt_horario_qs.filter(
                    Q(maestro__especialidad__icontains=oficio_query)
                    | Q(
                        maestro__servicios_ofrecidos__servicio__nombre__icontains=oficio_query
                    )
                )
            if comuna_obj:
                alt_horario_qs = alt_horario_qs.filter(
                    maestro__comunas__id=comuna_obj.pk
                )
            sugerencias_otro_horario = list(alt_horario_qs.distinct()[:4])

    return {
        "maestros": maestros,
        "criterio_orden": criterio_orden,
        "orden": orden,
        "sugerencias_otra_comuna": sugerencias_otra_comuna,
        "sugerencias_otro_horario": sugerencias_otro_horario,
        "servicios": Servicio.objects.filter(activo=True).order_by("nombre"),
        "comunas": Comuna.objects.filter(activa=True).order_by("nombre"),
        "filtros": {
            "oficio": oficio_query,
            "comuna": comuna_param,
            "horario": fecha_str,
        },
    }


def masters(request):
    if request.method == "POST" and request.POST.get("accion") == "notificar_comuna":
        return procesar_notificacion_comuna(request, redirect_name="masters")

    context = construir_contexto_busqueda_maestros(request)
    return render(request, "masters/maestros.html", context)