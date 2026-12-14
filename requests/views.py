from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Usuario
from audit.models import EventoAuditoria
from catalog.models import Comuna, Servicio
from core.emails import (
    notificar_mensaje_chat,
    notificar_nueva_solicitud_maestro,
    notificar_precio_final_propuesto,
    notificar_precio_final_resuelto,
    notificar_respuesta_maestro_cliente,
)
from core.middleware import cerrar_solicitudes_vencidas
from masters.models import MaestroServicio, PerfilMaestro
from masters.utils import texto_requiere_sec
from requests.models import (
    Cotizacion,
    Evaluacion,
    HistorialPrecioOrden,
    MensajeSolicitud,
    Orden,
    Solicitud,
)
from scheduling.models import BloqueDisponibilidad


def _puede_ver_solicitud(user, sol: Solicitud) -> bool:
    if sol.cliente_id == user.pk:
        return True
    if sol.maestro and sol.maestro.usuario_id == user.pk:
        return True
    altiro = getattr(user, "perfil_altiro", None)
    return bool(
        altiro and altiro.rol in (Usuario.Rol.CURADOR, Usuario.Rol.ADMINISTRADOR)
    )


@login_required
def mis_solicitudes(request):
    cerrar_solicitudes_vencidas()
    solicitudes = (
        Solicitud.objects.filter(cliente=request.user)
        .select_related("servicio", "comuna", "maestro", "maestro__usuario", "bloque")
        .order_by("-creada_en")
    )
    return render(
        request,
        "requests/mis_solicitudes.html",
        {"solicitudes": solicitudes, "rol": Usuario.Rol.CLIENTE},
    )


@login_required
def crear_solicitud(request):
    servicios = Servicio.objects.filter(activo=True).order_by("nombre")
    comunas = Comuna.objects.filter(activa=True).order_by("nombre")
    maestros = (
        PerfilMaestro.objects.filter(
            activo=True, estado_curaduria=PerfilMaestro.Estado.APROBADO
        )
        .select_related("usuario")
        .prefetch_related("comunas", "servicios_ofrecidos__servicio", "bloques")
        .order_by("-id")
    )

    maestro_pre = request.GET.get("maestro_id") or request.POST.get("maestro_id") or ""
    servicio_pre = request.GET.get("servicio_id") or request.POST.get("servicio_id") or ""
    bloque_pre = request.GET.get("bloque_id") or request.POST.get("bloque_id") or ""

    bloques_disponibles = BloqueDisponibilidad.objects.filter(
        reservado=False,
        inicio__gte=timezone.now(),
        maestro__activo=True,
        maestro__estado_curaduria=PerfilMaestro.Estado.APROBADO,
    ).select_related("maestro", "maestro__usuario")

    if request.method == "POST":
        servicio_id = request.POST.get("servicio_id")
        comuna_id = request.POST.get("comuna_id")
        maestro_id = request.POST.get("maestro_id")
        bloque_id = request.POST.get("bloque_id")
        descripcion = (request.POST.get("descripcion") or "").strip()
        direccion = (request.POST.get("direccion") or "").strip()

        servicio = get_object_or_404(Servicio, pk=servicio_id, activo=True)
        comuna = get_object_or_404(Comuna, pk=comuna_id, activa=True)
        maestro = None
        if maestro_id:
            maestro = get_object_or_404(
                PerfilMaestro,
                pk=maestro_id,
                activo=True,
                estado_curaduria=PerfilMaestro.Estado.APROBADO,
            )

        errores = []
        if not descripcion:
            errores.append("Describe el trabajo que necesitas realizar.")
        if not direccion:
            errores.append("Indica la dirección donde se realizará el servicio.")
        if maestro:
            if not maestro.tiene_antecedentes_vigentes():
                errores.append("El maestro seleccionado tiene antecedentes vencidos.")
            if (
                servicio.requiere_sec or texto_requiere_sec(servicio.nombre)
            ) and not maestro.tiene_sec_vigente():
                errores.append(
                    "Este servicio requiere licencia SEC vigente del maestro."
                )

        if errores:
            for e in errores:
                messages.error(request, e)
            return render(
                request,
                "requests/crear_solicitud.html",
                {
                    "servicios": servicios,
                    "comunas": comunas,
                    "maestros": maestros,
                    "bloques_disponibles": bloques_disponibles,
                    "maestro_pre": str(maestro_pre),
                    "servicio_pre": str(servicio_pre),
                    "bloque_pre": str(bloque_pre),
                    "form_data": request.POST,
                },
                status=400,
            )

        precio_pub = servicio.tarifa_referencial
        modalidad_pub = "por_trabajo"
        if maestro:
            ms = MaestroServicio.objects.filter(
                maestro=maestro, servicio=servicio, activo=True
            ).first()
            if ms:
                precio_pub = ms.precio
                modalidad_pub = ms.modalidad
            elif maestro.tarifa_base:
                precio_pub = maestro.tarifa_base

        with transaction.atomic():
            bloque = None
            if bloque_id:
                bloque = (
                    BloqueDisponibilidad.objects.select_for_update()
                    .filter(pk=bloque_id)
                    .first()
                )
                if not bloque or bloque.reservado or bloque.inicio < timezone.now():
                    messages.error(
                        request,
                        "El bloque horario seleccionado ya fue reservado por otra solicitud.",
                    )
                    return render(
                        request,
                        "requests/crear_solicitud.html",
                        {
                            "servicios": servicios,
                            "comunas": comunas,
                            "maestros": maestros,
                            "bloques_disponibles": bloques_disponibles,
                            "maestro_pre": str(maestro_pre),
                            "servicio_pre": str(servicio_pre),
                            "bloque_pre": str(bloque_pre),
                            "form_data": request.POST,
                        },
                        status=409,
                    )
                if maestro is None:
                    maestro = bloque.maestro
                bloque.reservado = True
                bloque.save(update_fields=["reservado"])

            sol = Solicitud.objects.create(
                cliente=request.user,
                maestro=maestro,
                servicio=servicio,
                comuna=comuna,
                bloque=bloque,
                descripcion=descripcion,
                direccion=direccion,
                precio_publicado=precio_pub,
                modalidad_publicada=modalidad_pub,
                fecha_limite_respuesta=timezone.now() + timedelta(hours=24),
                estado=Solicitud.Estado.PENDIENTE,
            )
            EventoAuditoria.objects.create(
                actor=request.user,
                accion="solicitud_creada",
                entidad="Solicitud",
                entidad_id=sol.pk,
                datos={"servicio": servicio.nombre, "precio_publicado": str(precio_pub)},
            )

        notificar_nueva_solicitud_maestro(sol)
        messages.success(
            request,
            f"Solicitud #{sol.pk} enviada correctamente. Precio publicado fijado: ${sol.precio_publicado}.",
        )
        return redirect("requests:detalle_solicitud", solicitud_id=sol.pk)

    return render(
        request,
        "requests/crear_solicitud.html",
        {
            "servicios": servicios,
            "comunas": comunas,
            "maestros": maestros,
            "bloques_disponibles": bloques_disponibles,
            "maestro_pre": str(maestro_pre),
            "servicio_pre": str(servicio_pre),
            "bloque_pre": str(bloque_pre),
            "form_data": {},
        },
    )


@login_required
def detalle_solicitud(request, solicitud_id):
    cerrar_solicitudes_vencidas()
    sol = get_object_or_404(
        Solicitud.objects.select_related(
            "cliente", "cliente__perfil_altiro", "maestro", "maestro__usuario", "servicio", "comuna", "bloque"
        ),
        pk=solicitud_id,
    )
    if not _puede_ver_solicitud(request.user, sol):
        raise PermissionDenied("No puedes acceder a esta solicitud.")

    es_cliente = sol.cliente_id == request.user.pk
    es_maestro = bool(sol.maestro and sol.maestro.usuario_id == request.user.pk)

    # RQ-16: ocultar dirección exacta y contacto del cliente mientras la solicitud esté pendiente para el maestro
    mostrar_contacto_cliente = es_cliente or (
        sol.estado != Solicitud.Estado.PENDIENTE
        and sol.estado != Solicitud.Estado.RECHAZADA
        and sol.estado != Solicitud.Estado.VENCIDA
    )

    orden = getattr(sol, "orden", None)
    mensajes_chat = sol.mensajes.select_related("autor").order_by("creado_en")
    historial_precios = (
        orden.historial_precios.select_related("actor").order_by("-creado_en")
        if orden
        else []
    )
    evaluacion = getattr(orden, "evaluacion", None) if orden else None

    return render(
        request,
        "requests/detalle_solicitud.html",
        {
            "solicitud": sol,
            "es_cliente": es_cliente,
            "es_maestro": es_maestro,
            "mostrar_contacto_cliente": mostrar_contacto_cliente,
            "orden": orden,
            "mensajes_chat": mensajes_chat,
            "historial_precios": historial_precios,
            "evaluacion": evaluacion,
        },
    )


@login_required
@require_POST
def responder_solicitud(request, solicitud_id, accion):
    sol = get_object_or_404(Solicitud, pk=solicitud_id)
    if not sol.maestro or sol.maestro.usuario_id != request.user.pk:
        raise PermissionDenied("Solo el maestro asignado puede responder esta solicitud.")

    if sol.estado != Solicitud.Estado.PENDIENTE:
        messages.error(request, "Esta solicitud ya fue respondida o cerrada.")
        return redirect("requests:detalle_solicitud", solicitud_id=sol.pk)

    accion = accion.lower()
    motivo = (request.POST.get("motivo") or "").strip()

    with transaction.atomic():
        sol = Solicitud.objects.select_for_update().get(pk=sol.pk)
        if accion == "aceptar":
            sol.estado = Solicitud.Estado.ACEPTADA
            sol.save(update_fields=["estado", "actualizada_en"])
            orden, _ = Orden.objects.get_or_create(
                solicitud=sol,
                defaults={
                    "cliente": sol.cliente,
                    "maestro": sol.maestro,
                    "bloque": sol.bloque,
                    "monto": sol.precio_publicado,
                    "estado": Orden.Estado.ACEPTADA,
                },
            )
            HistorialPrecioOrden.objects.create(
                orden=orden,
                actor=request.user,
                accion="precio_publicado_aceptado",
                monto=sol.precio_publicado,
                comentario="Orden aceptada por el maestro.",
            )
            EventoAuditoria.objects.create(
                actor=request.user,
                accion="solicitud_aceptada",
                entidad="Solicitud",
                entidad_id=sol.pk,
                datos={"orden_id": orden.pk},
            )
            notificar_respuesta_maestro_cliente(sol)
            messages.success(
                request,
                f"Solicitud #{sol.pk} aceptada. Ahora puedes ver los datos de contacto del cliente.",
            )
        elif accion == "rechazar":
            sol.estado = Solicitud.Estado.RECHAZADA
            sol.motivo_cierre = motivo or "Rechazada por el maestro."
            sol.save(update_fields=["estado", "motivo_cierre", "actualizada_en"])
            if sol.bloque and sol.bloque.reservado:
                sol.bloque.reservado = False
                sol.bloque.save(update_fields=["reservado"])
            EventoAuditoria.objects.create(
                actor=request.user,
                accion="solicitud_rechazada",
                entidad="Solicitud",
                entidad_id=sol.pk,
                datos={"motivo": sol.motivo_cierre},
            )
            notificar_respuesta_maestro_cliente(sol)
            messages.info(request, "Solicitud rechazada.")
        else:
            messages.error(request, "Acción no válida.")

    return redirect("requests:detalle_solicitud", solicitud_id=sol.pk)


@login_required
@require_POST
def cancelar_solicitud(request, solicitud_id):
    sol = get_object_or_404(Solicitud, pk=solicitud_id)
    if sol.cliente_id != request.user.pk:
        raise PermissionDenied("Solo el cliente titular puede cancelar la solicitud.")

    if sol.estado not in (Solicitud.Estado.PENDIENTE, Solicitud.Estado.ACEPTADA):
        messages.error(request, "No es posible cancelar esta solicitud en su estado actual.")
        return redirect("requests:detalle_solicitud", solicitud_id=sol.pk)

    motivo = (request.POST.get("motivo") or "Cancelada por el cliente.").strip()
    with transaction.atomic():
        sol.estado = Solicitud.Estado.CANCELADA
        sol.motivo_cierre = motivo
        sol.save(update_fields=["estado", "motivo_cierre", "actualizada_en"])
        if sol.bloque and sol.bloque.reservado:
            sol.bloque.reservado = False
            sol.bloque.save(update_fields=["reservado"])
        if hasattr(sol, "orden"):
            sol.orden.estado = Orden.Estado.CANCELADA
            sol.orden.save(update_fields=["estado", "actualizada_en"])
        EventoAuditoria.objects.create(
            actor=request.user,
            accion="solicitud_cancelada",
            entidad="Solicitud",
            entidad_id=sol.pk,
            datos={"motivo": motivo},
        )
    messages.info(request, "Solicitud cancelada y bloque horario liberado.")
    return redirect("requests:detalle_solicitud", solicitud_id=sol.pk)


@login_required
def chat_panel(request, solicitud_id=None):
    cerrar_solicitudes_vencidas()
    perfil_maestro = getattr(request.user, "perfil_maestro", None)
    qs = (
        Solicitud.objects.filter(cliente=request.user)
        if not perfil_maestro
        else Solicitud.objects.filter(maestro=perfil_maestro) | Solicitud.objects.filter(cliente=request.user)
    )
    solicitudes = (
        qs.distinct()
        .select_related(
            "cliente",
            "cliente__perfil_altiro",
            "maestro",
            "maestro__usuario",
            "servicio",
            "comuna",
            "bloque",
        )
        .prefetch_related("mensajes__autor")
        .order_by("-actualizada_en", "-creada_en")
    )

    conversaciones = []
    solicitud_activa = None
    for s in solicitudes:
        es_cliente = s.cliente_id == request.user.pk
        mostrar_contacto = es_cliente or s.estado not in (
            Solicitud.Estado.PENDIENTE,
            Solicitud.Estado.RECHAZADA,
            Solicitud.Estado.VENCIDA,
        )
        if es_cliente:
            if s.maestro:
                contraparte = s.maestro.usuario.get_full_name() or s.maestro.usuario.username
                rol_contraparte = "Maestro"
            else:
                contraparte = "Maestro por asignar"
                rol_contraparte = "Pendiente"
        else:
            if mostrar_contacto:
                contraparte = s.cliente.get_full_name() or s.cliente.username
            else:
                contraparte = f"Cliente · Solicitud #{s.pk}"
            rol_contraparte = "Cliente"

        partes = [p[0].upper() for p in contraparte.split()[:2] if p]
        iniciales = "".join(partes) or "AT"
        mensajes_lista = list(s.mensajes.all())
        mensajes_lista.sort(key=lambda m: m.creado_en)
        ultimo = mensajes_lista[-1] if mensajes_lista else None

        item = {
            "solicitud": s,
            "es_cliente": es_cliente,
            "mostrar_contacto": mostrar_contacto,
            "contraparte": contraparte,
            "rol_contraparte": rol_contraparte,
            "iniciales": iniciales,
            "ultimo_mensaje": ultimo,
            "total_mensajes": len(mensajes_lista),
            "mensajes": mensajes_lista,
        }
        conversaciones.append(item)
        if solicitud_id is not None and s.pk == int(solicitud_id):
            solicitud_activa = item

    if solicitud_id is not None and solicitud_activa is None:
        sol_extra = get_object_or_404(
            Solicitud.objects.select_related(
                "cliente", "cliente__perfil_altiro", "maestro", "maestro__usuario", "servicio", "comuna", "bloque"
            ),
            pk=solicitud_id,
        )
        if not _puede_ver_solicitud(request.user, sol_extra):
            raise PermissionDenied("No tienes acceso al chat de esta solicitud.")

    if solicitud_activa is None and conversaciones:
        solicitud_activa = conversaciones[0]

    return render(
        request,
        "requests/chat_panel.html",
        {
            "conversaciones": conversaciones,
            "activa": solicitud_activa,
            "tiene_solicitud_param": solicitud_id is not None,
        },
    )


@login_required
@require_POST
def enviar_mensaje(request, solicitud_id):
    sol = get_object_or_404(Solicitud, pk=solicitud_id)
    es_cliente = sol.cliente_id == request.user.pk
    es_maestro = bool(sol.maestro and sol.maestro.usuario_id == request.user.pk)
    if not (es_cliente or es_maestro):
        raise PermissionDenied("No tienes acceso al chat de esta solicitud.")

    es_ajax = (
        request.headers.get("x-requested-with") == "XMLHttpRequest"
        or request.POST.get("ajax") == "1"
    )
    origen = (request.POST.get("origen") or "").strip()
    contenido = (request.POST.get("contenido") or "").strip()

    if not contenido:
        if es_ajax:
            return JsonResponse({"ok": False, "error": "Escribe un mensaje antes de enviarlo."}, status=400)
        messages.error(request, "Escribe un mensaje antes de enviarlo.")
        if origen == "chat":
            return redirect("requests:chat_solicitud", solicitud_id=sol.pk)
        return redirect(f"{reverse('requests:detalle_solicitud', args=[sol.pk])}#chat-privado")

    msg_obj = MensajeSolicitud.objects.create(
        solicitud=sol,
        autor=request.user,
        contenido=contenido,
    )
    sol.save(update_fields=["actualizada_en"])
    notificar_mensaje_chat(sol, request.user, contenido)

    if es_ajax:
        local_dt = timezone.localtime(msg_obj.creado_en)
        return JsonResponse(
            {
                "ok": True,
                "mensaje": {
                    "id": msg_obj.pk,
                    "autor": "Tú",
                    "contenido": msg_obj.contenido,
                    "hora": local_dt.strftime("%d/%m/%Y %H:%M"),
                    "hora_corta": local_dt.strftime("%H:%M"),
                },
            }
        )

    if origen == "chat":
        return redirect("requests:chat_solicitud", solicitud_id=sol.pk)
    return redirect(f"{reverse('requests:detalle_solicitud', args=[sol.pk])}#chat-privado")


@login_required
def mensajes_json(request, solicitud_id):
    sol = get_object_or_404(
        Solicitud.objects.select_related("cliente", "maestro", "maestro__usuario"),
        pk=solicitud_id,
    )
    if not _puede_ver_solicitud(request.user, sol):
        return JsonResponse({"ok": False, "error": "Sin permisos"}, status=403)

    es_cliente = sol.cliente_id == request.user.pk
    mostrar_contacto = es_cliente or sol.estado not in (
        Solicitud.Estado.PENDIENTE,
        Solicitud.Estado.RECHAZADA,
        Solicitud.Estado.VENCIDA,
    )

    try:
        after_id = int(request.GET.get("after_id") or "0")
    except ValueError:
        after_id = 0

    qs = sol.mensajes.select_related("autor").order_by("creado_en", "pk")
    total = qs.count()
    if after_id > 0:
        qs = qs.filter(pk__gt=after_id)

    items = []
    for m in qs:
        es_mio = m.autor_id == request.user.pk
        if es_mio:
            autor_label = "Tú"
        elif m.autor_id == sol.cliente_id:
            if mostrar_contacto:
                autor_label = sol.cliente.first_name or sol.cliente.username
            else:
                autor_label = f"Cliente · Solicitud #{sol.pk}"
        else:
            autor_label = m.autor.get_full_name() or m.autor.username

        items.append(
            {
                "id": m.pk,
                "es_mio": es_mio,
                "autor": autor_label,
                "contenido": m.contenido,
                "hora": timezone.localtime(m.creado_en).strftime("%d/%m/%Y %H:%M"),
                "hora_corta": timezone.localtime(m.creado_en).strftime("%H:%M"),
            }
        )

    return JsonResponse({"ok": True, "mensajes": items, "total": total})


@login_required
def chat_resumen_json(request):
    perfil_maestro = getattr(request.user, "perfil_maestro", None)
    qs = (
        Solicitud.objects.filter(cliente=request.user)
        if not perfil_maestro
        else Solicitud.objects.filter(maestro=perfil_maestro) | Solicitud.objects.filter(cliente=request.user)
    )
    solicitudes = (
        qs.distinct()
        .prefetch_related("mensajes")
        .order_by("-actualizada_en", "-creada_en")
    )

    resumen = []
    for s in solicitudes:
        mensajes_lista = list(s.mensajes.all())
        mensajes_lista.sort(key=lambda m: (m.creado_en, m.pk))
        ultimo = mensajes_lista[-1] if mensajes_lista else None
        if ultimo:
            prefijo = "Tú: " if ultimo.autor_id == request.user.pk else ""
            texto = f"{prefijo}{ultimo.contenido}"
            preview = texto if len(texto) <= 46 else texto[:45] + "…"
            hora = timezone.localtime(ultimo.creado_en).strftime("%H:%M")
        else:
            preview = f"{s.get_estado_display()} · Sin mensajes aún"
            hora = timezone.localtime(s.creada_en).strftime("%d/%m")
        resumen.append(
            {
                "id": s.pk,
                "preview": preview,
                "hora": hora,
                "total": len(mensajes_lista),
            }
        )
    return JsonResponse({"ok": True, "conversaciones": resumen})


@login_required
@require_POST
def proponer_precio_final(request, orden_id):
    orden = get_object_or_404(Orden, pk=orden_id)
    if orden.maestro.usuario_id != request.user.pk:
        raise PermissionDenied("Solo el maestro de esta orden puede proponer precio final.")

    if orden.estado not in (
        Orden.Estado.ACEPTADA,
        Orden.Estado.EN_CURSO,
        Orden.Estado.PRECIO_OBJETADO,
    ):
        messages.error(request, "Esta orden no permite proponer un nuevo precio final.")
        return redirect("requests:detalle_solicitud", solicitud_id=orden.solicitud_id)

    try:
        precio = int(request.POST.get("precio_final") or "0")
        if precio <= 0:
            raise ValueError()
    except ValueError:
        messages.error(request, "Ingresa un precio final válido mayor a $0.")
        return redirect("requests:detalle_solicitud", solicitud_id=orden.solicitud_id)

    comentario = (request.POST.get("comentario") or "").strip()
    with transaction.atomic():
        orden.precio_final_propuesto = precio
        orden.estado = Orden.Estado.PRECIO_PROPUESTO
        orden.save(
            update_fields=["precio_final_propuesto", "estado", "actualizada_en"]
        )
        orden.solicitud.estado = Solicitud.Estado.PRECIO_PROPUESTO
        orden.solicitud.save(update_fields=["estado", "actualizada_en"])
        HistorialPrecioOrden.objects.create(
            orden=orden,
            actor=request.user,
            accion="precio_final_propuesto",
            monto=precio,
            comentario=comentario or "Propuesta de precio final del maestro.",
        )
        EventoAuditoria.objects.create(
            actor=request.user,
            accion="proponer_precio_final",
            entidad="Orden",
            entidad_id=orden.pk,
            datos={"precio_final": precio},
        )
    notificar_precio_final_propuesto(orden)
    messages.success(
        request, f"Precio final ${precio} enviado al cliente para aprobación."
    )
    return redirect("requests:detalle_solicitud", solicitud_id=orden.solicitud_id)


@login_required
@require_POST
def resolver_precio_final(request, orden_id, decision):
    orden = get_object_or_404(Orden, pk=orden_id)
    if orden.cliente_id != request.user.pk:
        raise PermissionDenied("Solo el cliente puede aprobar u objetar el precio final.")

    if orden.estado != Orden.Estado.PRECIO_PROPUESTO:
        messages.error(request, "No hay un precio final propuesto pendiente de respuesta.")
        return redirect("requests:detalle_solicitud", solicitud_id=orden.solicitud_id)

    decision = decision.lower()
    motivo = (request.POST.get("motivo") or "").strip()

    with transaction.atomic():
        if decision == "aprobar":
            orden.precio_final_acordado = orden.precio_final_propuesto
            orden.estado = Orden.Estado.FINALIZADA
            orden.save(
                update_fields=["precio_final_acordado", "estado", "actualizada_en"]
            )
            orden.solicitud.estado = Solicitud.Estado.COMPLETADA
            orden.solicitud.save(update_fields=["estado", "actualizada_en"])
            HistorialPrecioOrden.objects.create(
                orden=orden,
                actor=request.user,
                accion="precio_final_aprobado",
                monto=orden.precio_final_acordado,
                comentario="Cliente aprobó el precio final.",
            )
            EventoAuditoria.objects.create(
                actor=request.user,
                accion="aprobar_precio_final",
                entidad="Orden",
                entidad_id=orden.pk,
                datos={"monto": str(orden.precio_final_acordado)},
            )
            notificar_precio_final_resuelto(orden, aprobado=True)
            messages.success(
                request, "Precio final aprobado y trabajo marcado como finalizado. ¡Ya puedes evaluarlo!"
            )
        elif decision == "objetar":
            if not motivo:
                messages.error(request, "Debes indicar el motivo de tu objeción.")
                return redirect(
                    "requests:detalle_solicitud", solicitud_id=orden.solicitud_id
                )
            orden.estado = Orden.Estado.PRECIO_OBJETADO
            orden.motivo_objecion = motivo
            orden.save(update_fields=["estado", "motivo_objecion", "actualizada_en"])
            orden.solicitud.estado = Solicitud.Estado.EN_PROCESO
            orden.solicitud.save(update_fields=["estado", "actualizada_en"])
            HistorialPrecioOrden.objects.create(
                orden=orden,
                actor=request.user,
                accion="precio_final_objetado",
                monto=orden.precio_final_propuesto,
                comentario=motivo,
            )
            EventoAuditoria.objects.create(
                actor=request.user,
                accion="objetar_precio_final",
                entidad="Orden",
                entidad_id=orden.pk,
                datos={"motivo": motivo},
            )
            notificar_precio_final_resuelto(orden, aprobado=False, motivo=motivo)
            messages.warning(
                request, "Precio objetado. Se notificó al maestro para que revise el monto."
            )
        else:
            messages.error(request, "Decisión inválida.")

    return redirect("requests:detalle_solicitud", solicitud_id=orden.solicitud_id)


@login_required
@require_POST
def evaluar_orden(request, orden_id):
    orden = get_object_or_404(Orden, pk=orden_id)
    if orden.cliente_id != request.user.pk:
        raise PermissionDenied("Solo el cliente de esta orden puede evaluarla.")

    if orden.estado != Orden.Estado.FINALIZADA:
        messages.error(
            request, "Solo puedes evaluar órdenes que hayan sido finalizadas."
        )
        return redirect("requests:detalle_solicitud", solicitud_id=orden.solicitud_id)

    if Evaluacion.objects.filter(orden=orden).exists():
        return HttpResponse("Esta orden ya fue evaluada.", status=409)

    try:
        nota = int(request.POST.get("nota") or "0")
        if not (1 <= nota <= 5):
            raise ValueError()
    except ValueError:
        messages.error(request, "La calificación debe estar entre 1 y 5 estrellas.")
        return redirect("requests:detalle_solicitud", solicitud_id=orden.solicitud_id)

    comentario = (request.POST.get("comentario") or "").strip()
    try:
        Evaluacion.objects.create(
            orden=orden,
            cliente=request.user,
            maestro=orden.maestro,
            nota=nota,
            comentario=comentario,
        )
    except IntegrityError:
        return HttpResponse("Esta orden ya fue evaluada.", status=409)

    EventoAuditoria.objects.create(
        actor=request.user,
        accion="orden_evaluada",
        entidad="Orden",
        entidad_id=orden.pk,
        datos={"nota": nota},
    )
    messages.success(request, "¡Gracias por tu evaluación!")
    return redirect("requests:detalle_solicitud", solicitud_id=orden.solicitud_id)


@login_required
def cotizaciones_maestro(request):
    cerrar_solicitudes_vencidas()
    perfil = getattr(request.user, "perfil_maestro", None)
    if not perfil:
        raise PermissionDenied("Solo los maestros tienen acceso a esta bandeja.")

    solicitudes = (
        Solicitud.objects.filter(maestro=perfil)
        .select_related("servicio", "comuna", "bloque")
        .order_by("-creada_en")
    )
    return render(
        request,
        "requests/cotizaciones_maestro.html",
        {"perfil": perfil, "solicitudes": solicitudes, "rol": Usuario.Rol.MAESTRO},
    )


@login_required
def pendientes_maestro_json(request):
    cerrar_solicitudes_vencidas()
    perfil = getattr(request.user, "perfil_maestro", None)
    if not perfil:
        return JsonResponse({"error": "Solo maestros"}, status=403)

    pendientes = Solicitud.objects.filter(
        maestro=perfil, estado=Solicitud.Estado.PENDIENTE
    ).select_related("servicio", "comuna", "bloque")

    # RQ-16: NO exponer nombre, correo, teléfono ni dirección del cliente mientras esté pendiente
    data = [
        {
            "id": s.pk,
            "servicio": s.servicio.nombre,
            "comuna": s.comuna.nombre,
            "descripcion": s.descripcion,
            "precio_publicado": int(s.precio_publicado),
            "estado": s.estado,
            "bloque": s.bloque.inicio.isoformat() if s.bloque else None,
        }
        for s in pendientes
    ]
    return JsonResponse({"pendientes": data})


@login_required
def mis_ordenes(request):
    perfil = getattr(request.user, "perfil_maestro", None)
    if perfil:
        ordenes = Orden.objects.filter(maestro=perfil)
        rol = Usuario.Rol.MAESTRO
    else:
        ordenes = Orden.objects.filter(cliente=request.user)
        rol = Usuario.Rol.CLIENTE

    ordenes = ordenes.select_related(
        "solicitud", "solicitud__servicio", "solicitud__comuna", "cliente", "maestro", "maestro__usuario"
    ).order_by("-creada_en")
    return render(
        request,
        "requests/mis_ordenes.html",
        {"ordenes": ordenes, "rol": rol},
    )


@login_required
@require_POST
def aceptar_cotizacion_view(request, cotizacion_id):
    cotizacion = get_object_or_404(Cotizacion, pk=cotizacion_id)
    if cotizacion.solicitud.cliente_id != request.user.pk:
        raise PermissionDenied("No tienes permiso para aceptar esta cotización.")

    with transaction.atomic():
        sol = Solicitud.objects.select_for_update().get(pk=cotizacion.solicitud_id)
        cotizacion.estado = Cotizacion.Estado.ACEPTADA
        cotizacion.save(update_fields=["estado"])
        Cotizacion.objects.filter(solicitud=sol).exclude(pk=cotizacion.pk).update(
            estado=Cotizacion.Estado.RECHAZADA
        )
        sol.maestro = cotizacion.maestro
        sol.estado = Solicitud.Estado.ACEPTADA
        sol.precio_publicado = cotizacion.monto
        sol.save(update_fields=["maestro", "estado", "precio_publicado", "actualizada_en"])

        orden, _ = Orden.objects.update_or_create(
            solicitud=sol,
            defaults={
                "cliente": sol.cliente,
                "maestro": cotizacion.maestro,
                "bloque": sol.bloque,
                "monto": cotizacion.monto,
                "estado": Orden.Estado.ACEPTADA,
            },
        )
        EventoAuditoria.objects.create(
            actor=request.user,
            accion="cotizacion_aceptada",
            entidad="Orden",
            entidad_id=orden.pk,
            datos={"cotizacion_id": cotizacion.pk, "monto": str(cotizacion.monto)},
        )

    messages.success(request, f"Cotización #{cotizacion.pk} aceptada. Orden #{orden.pk} creada.")
    return redirect("requests:detalle_solicitud", solicitud_id=sol.pk)
