import calendar
from datetime import date, datetime, time, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.models import Usuario
from audit.models import EventoAuditoria
from masters.models import PerfilMaestro
from scheduling.forms import DisponibilidadForm, DisponibilidadSemanalForm
from scheduling.models import BloqueDisponibilidad, DisponibilidadSemanal
from scheduling.services import generar_bloques_semanales

MESES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def _perfil_maestro(request):
    perfil = getattr(request.user, "perfil_maestro", None)
    if not perfil:
        raise PermissionDenied("Solo los maestros pueden gestionar disponibilidad.")
    return perfil


@login_required
def agenda_semanal(request):
    perfil = _perfil_maestro(request)
    agenda_id = (
        request.POST.get("agenda_id")
        if request.method == "POST"
        else request.GET.get("agenda")
    )

    if request.method == "POST" and request.POST.get("accion") == "alternar_agenda":
        agenda = get_object_or_404(
            DisponibilidadSemanal,
            maestro=perfil,
            pk=request.POST.get("item_id"),
        )
        agenda.activa = not agenda.activa
        with transaction.atomic():
            agenda.save(update_fields=["activa"])
            EventoAuditoria.objects.create(
                actor=request.user,
                accion=(
                    "activar_agenda_semanal"
                    if agenda.activa
                    else "desactivar_agenda_semanal"
                ),
                entidad="DisponibilidadSemanal",
                entidad_id=agenda.pk,
                datos={"dia_semana": agenda.dia_semana},
            )
        if agenda.activa:
            generar_bloques_semanales(perfil)
        messages.success(request, "El estado del horario semanal se actualizó.")
        return redirect("requests:agenda_semanal")

    instancia = (
        get_object_or_404(DisponibilidadSemanal, maestro=perfil, pk=agenda_id)
        if agenda_id
        else DisponibilidadSemanal()
    )
    form = DisponibilidadSemanalForm(
        request.POST if request.method == "POST" else None,
        instance=instancia,
    )
    if request.method == "POST" and form.is_valid():
        agenda = form.save(commit=False)
        agenda.maestro = perfil
        try:
            with transaction.atomic():
                agenda.save()
                EventoAuditoria.objects.create(
                    actor=request.user,
                    accion=(
                        "actualizar_agenda_semanal"
                        if agenda_id
                        else "crear_agenda_semanal"
                    ),
                    entidad="DisponibilidadSemanal",
                    entidad_id=agenda.pk,
                    datos={
                        "dia_semana": agenda.dia_semana,
                        "hora_inicio": agenda.hora_inicio.isoformat(),
                        "hora_fin": agenda.hora_fin.isoformat(),
                        "activa": agenda.activa,
                    },
                )
        except IntegrityError:
            form.add_error(
                "dia_semana",
                "Ya existe un horario igual para ese día.",
            )
        else:
            if agenda.activa:
                generar_bloques_semanales(perfil)
            messages.success(
                request,
                "El horario semanal se guardó y se generaron los próximos bloques.",
            )
            return redirect("requests:agenda_semanal")

    return render(
        request,
        "scheduling/agenda_semanal.html",
        {
            "rol": Usuario.Rol.MAESTRO,
            "usuario": request.user,
            "perfil": perfil,
            "form": form,
            "agendas": perfil.disponibilidades_semanales.all(),
            "editando": bool(instancia.pk),
        },
    )


@login_required
def disponibilidad_maestro(request):
    perfil = _perfil_maestro(request)
    hoy = timezone.localdate()
    try:
        fecha_seleccionada = date.fromisoformat(request.GET.get("fecha", ""))
    except ValueError:
        fecha_seleccionada = hoy
    if not request.GET.get("fecha"):
        fecha_seleccionada = hoy

    url_calendario = reverse("requests:disponibilidad_maestro")

    semanas = calendar.Calendar(firstweekday=0).monthdatescalendar(
        fecha_seleccionada.year, fecha_seleccionada.month
    )
    inicio_mes_anterior = date(
        fecha_seleccionada.year, fecha_seleccionada.month, 1
    ) - timedelta(days=1)
    inicio_mes_siguiente = (
        date(
            fecha_seleccionada.year,
            fecha_seleccionada.month,
            calendar.monthrange(fecha_seleccionada.year, fecha_seleccionada.month)[1],
        )
        + timedelta(days=1)
    )
    bloques_mes = perfil.bloques.filter(
        inicio__date__gte=semanas[0][0],
        inicio__date__lte=semanas[-1][-1],
    ).order_by("inicio")
    conteo_por_dia = {}
    for bloque in bloques_mes:
        dia = timezone.localtime(bloque.inicio).date()
        conteo_por_dia[dia] = conteo_por_dia.get(dia, 0) + 1

    calendario = [
        [
            {
                "fecha": dia,
                "seleccionado": dia == fecha_seleccionada,
                "mes_actual": dia.month == fecha_seleccionada.month,
                "cantidad": conteo_por_dia.get(dia, 0),
            }
            for dia in semana
        ]
        for semana in semanas
    ]

    if request.method == "POST" and request.POST.get("accion") == "eliminar_bloque":
        bloque = get_object_or_404(
            BloqueDisponibilidad,
            pk=request.POST.get("bloque_id"),
            maestro=perfil,
        )
        if bloque.reservado:
            messages.error(request, "No puedes eliminar un bloque ya reservado.")
        else:
            bloque_id = bloque.pk
            with transaction.atomic():
                bloque.delete()
                EventoAuditoria.objects.create(
                    actor=request.user,
                    accion="eliminar_bloque_disponibilidad",
                    entidad="BloqueDisponibilidad",
                    entidad_id=bloque_id,
                    datos={
                        "inicio": bloque.inicio.isoformat(),
                        "fin": bloque.fin.isoformat(),
                    },
                )
            messages.info(request, "Bloque horario eliminado.")
        return redirect(f"{url_calendario}?fecha={fecha_seleccionada.isoformat()}")

    initial = {}
    if fecha_seleccionada >= hoy:
        if fecha_seleccionada == hoy:
            ahora_local = timezone.localtime()
            inicio_inicial = ahora_local.replace(
                minute=0, second=0, microsecond=0
            ) + timedelta(hours=1)
        else:
            inicio_inicial = timezone.make_aware(
                datetime.combine(fecha_seleccionada, time(9, 0)),
                timezone.get_current_timezone(),
            )
        initial = {"inicio": inicio_inicial, "fin": inicio_inicial + timedelta(hours=1)}
    form = DisponibilidadForm(
        request.POST if request.method == "POST" else None,
        initial=initial,
    )
    if request.method == "POST" and request.POST.get("accion") != "eliminar_bloque":
        if form.is_valid():
            inicio = form.cleaned_data["inicio"]
            fin = form.cleaned_data["fin"]
            with transaction.atomic():
                PerfilMaestro.objects.select_for_update().get(pk=perfil.pk)
                se_traslapa = perfil.bloques.filter(
                    inicio__lt=fin,
                    fin__gt=inicio,
                ).exists()
                if se_traslapa:
                    form.add_error(None, "Ese bloque horario se solapa con otro existente.")
                else:
                    bloque = BloqueDisponibilidad.objects.create(
                        maestro=perfil,
                        inicio=inicio,
                        fin=fin,
                    )
                    EventoAuditoria.objects.create(
                        actor=request.user,
                        accion="crear_bloque_disponibilidad",
                        entidad="BloqueDisponibilidad",
                        entidad_id=bloque.pk,
                        datos={
                            "inicio": bloque.inicio.isoformat(),
                            "fin": bloque.fin.isoformat(),
                        },
                    )
                    messages.success(request, "Bloque de disponibilidad agregado.")
                    return redirect(
                        f"{url_calendario}?fecha="
                        f"{timezone.localtime(inicio).date().isoformat()}"
                    )

    bloques_dia = list(
        perfil.bloques.filter(inicio__date=fecha_seleccionada).order_by("inicio")
    )
    for bloque in bloques_dia:
        bloque.puede_eliminar = not bloque.reservado

    return render(
        request,
        "scheduling/disponibilidad_maestro.html",
        {
            "rol": Usuario.Rol.MAESTRO,
            "usuario": request.user,
            "perfil": perfil,
            "form": form,
            "calendario": calendario,
            "fecha_seleccionada": fecha_seleccionada,
            "nombre_mes": MESES[fecha_seleccionada.month - 1],
            "mes_anterior": inicio_mes_anterior.replace(day=1),
            "mes_siguiente": inicio_mes_siguiente.replace(day=1),
            "dias_semana": ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"],
            "bloques_dia": bloques_dia,
            "hoy": hoy,
        },
    )
