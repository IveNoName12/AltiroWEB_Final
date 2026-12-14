import mimetypes

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db.models import Avg, Count
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AvisoSistema, Usuario
from audit.models import EventoAuditoria
from catalog.models import Comuna, Servicio
from core.emails import notificar_decision_curaduria, notificar_seguridad_cuenta
from masters.models import Licencia, PerfilMaestro
from masters.utils import formatear_rut
from requests.models import Cotizacion, Evaluacion, Orden, ReclamoEvaluacion, Solicitud

signer = TimestampSigner()


def generar_token_documento(doc_tipo, doc_id):
    return signer.sign(f"{doc_tipo}:{doc_id}")


def _validar_token_documento(token, tipo_esperado, id_esperado, max_age=300):
    raw = signer.unsign(token, max_age=max_age)
    doc_tipo, doc_id_str = raw.split(":", 1)
    if doc_tipo != tipo_esperado or int(doc_id_str) != int(id_esperado):
        raise BadSignature("Token no corresponde al documento.")


def _rol(request):
    try:
        rol = request.user.perfil_altiro.rol
    except Exception as exc:
        raise PermissionDenied("La cuenta no tiene un rol configurado.") from exc

    if rol in (
        Usuario.Rol.CURADOR,
        Usuario.Rol.ADMINISTRADOR,
        Usuario.Rol.ADMIN_COMERCIAL,
    ):
        return rol

    tiene_maestro_aprobado = PerfilMaestro.objects.filter(
        usuario=request.user,
        estado_curaduria=PerfilMaestro.Estado.APROBADO,
        activo=True,
    ).exists()
    if tiene_maestro_aprobado:
        return Usuario.Rol.MAESTRO

    return rol


def _requiere_moderador(request):
    rol = _rol(request)
    if rol not in (Usuario.Rol.CURADOR, Usuario.Rol.ADMINISTRADOR):
        raise PermissionDenied("No tienes permisos para acceder al panel de curaduría.")
    return rol


def _requiere_comercial(request):
    rol = _rol(request)
    if rol not in (Usuario.Rol.ADMIN_COMERCIAL, Usuario.Rol.ADMINISTRADOR):
        raise PermissionDenied("No tienes permisos para acceder al panel comercial.")
    return rol


@login_required
def dashboard(request):
    rol = _rol(request)
    perfil_postulante = PerfilMaestro.objects.filter(usuario=request.user).first()
    postulacion_pendiente = bool(
        perfil_postulante
        and perfil_postulante.estado_curaduria == PerfilMaestro.Estado.PENDIENTE
    )
    avisos = AvisoSistema.objects.filter(usuario=request.user)[:5]

    context = {
        "rol": rol,
        "usuario": request.user,
        "postulacion_pendiente": postulacion_pendiente,
        "perfil_postulante": perfil_postulante,
        "avisos": avisos,
    }

    if rol == Usuario.Rol.CLIENTE:
        context.update(
            {
                "solicitudes": Solicitud.objects.filter(cliente=request.user)
                .select_related("servicio", "comuna", "maestro", "maestro__usuario")
                .order_by("-creada_en")[:5],
                "ordenes": Orden.objects.filter(cliente=request.user)
                .select_related("maestro", "maestro__usuario", "solicitud__servicio")
                .order_by("-creada_en")[:5],
                "cotizaciones": Solicitud.objects.filter(
                    cliente=request.user, estado=Solicitud.Estado.PENDIENTE
                ).count(),
            }
        )
        template = "accounts/dashboard_cliente.html"

    elif rol == Usuario.Rol.MAESTRO:
        perfil = getattr(request.user, "perfil_maestro", None)
        licencias = perfil.licencias.all() if perfil else []
        context.update(
            {
                "perfil": perfil,
                "licencias": licencias,
                "solicitudes_pendientes": (
                    Solicitud.objects.filter(
                        maestro=perfil, estado=Solicitud.Estado.PENDIENTE
                    )
                    .select_related("servicio", "comuna", "bloque")
                    .order_by("-creada_en")[:5]
                    if perfil
                    else []
                ),
                "cotizaciones": (
                    Cotizacion.objects.filter(maestro=perfil).order_by("-creada_en")[:5]
                    if perfil
                    else []
                ),
                "ordenes": (
                    Orden.objects.filter(maestro=perfil)
                    .select_related("cliente", "solicitud__servicio")
                    .order_by("-creada_en")[:5]
                    if perfil
                    else []
                ),
                "bloques": (
                    perfil.bloques.filter(
                        reservado=False, inicio__gte=timezone.now()
                    ).count()
                    if perfil
                    else 0
                ),
            }
        )
        template = "accounts/dashboard_maestro.html"

    elif rol == Usuario.Rol.ADMIN_COMERCIAL:
        resumen_eval = Evaluacion.objects.aggregate(
            promedio=Avg("nota"), total=Count("id")
        )
        context.update(
            {
                "total_comunas": Comuna.objects.filter(activa=True).count(),
                "total_servicios": Servicio.objects.filter(activo=True).count(),
                "total_maestros": PerfilMaestro.objects.filter(
                    estado_curaduria=PerfilMaestro.Estado.APROBADO, activo=True
                ).count(),
                "ordenes_finalizadas": Orden.objects.filter(
                    estado=Orden.Estado.FINALIZADA
                ).count(),
                "promedio_eval": round(resumen_eval["promedio"] or 0, 1),
                "total_eval": resumen_eval["total"],
                "evaluaciones_recientes": Evaluacion.objects.select_related(
                    "cliente", "maestro", "maestro__usuario", "orden"
                )[:5],
                "servicios_lista": Servicio.objects.order_by("nombre")[:6],
                "comunas_lista": Comuna.objects.order_by("nombre")[:6],
            }
        )
        template = "accounts/dashboard_comercial.html"

    else:
        context.update(
            {
                "pendientes": PerfilMaestro.objects.filter(
                    estado_curaduria=PerfilMaestro.Estado.PENDIENTE
                ).count(),
                "observados": PerfilMaestro.objects.filter(
                    estado_curaduria=PerfilMaestro.Estado.OBSERVADO
                ).count(),
                "maestros": PerfilMaestro.objects.filter(
                    estado_curaduria=PerfilMaestro.Estado.APROBADO, activo=True
                ).count(),
                "servicios": Servicio.objects.filter(activo=True).count(),
                "eventos": EventoAuditoria.objects.count(),
                "avisos_curador": AvisoSistema.objects.filter(
                    destinatario_rol=Usuario.Rol.CURADOR
                )[:5],
            }
        )
        template = "accounts/dashboard_moderador.html"

    return render(request, template, context)


@login_required
def dashboard_buscarMaestros(request):
    from lookMasters.views import (
        construir_contexto_busqueda_maestros,
        procesar_notificacion_comuna,
    )

    if request.method == "POST" and request.POST.get("accion") == "notificar_comuna":
        return procesar_notificacion_comuna(
            request, redirect_name="dashboard_buscar_maestros"
        )

    context = construir_contexto_busqueda_maestros(request)
    return render(request, "accounts/dashboard_buscarMastery.html", context)


@login_required
def admin_curaduria(request):
    rol = _requiere_moderador(request)
    estado_filtro = request.GET.get("estado", PerfilMaestro.Estado.PENDIENTE).lower()
    perfiles = PerfilMaestro.objects.select_related("usuario").prefetch_related(
        "licencias", "comunas"
    )
    pendientes = PerfilMaestro.objects.filter(
        estado_curaduria=PerfilMaestro.Estado.PENDIENTE
    )
    observados = PerfilMaestro.objects.filter(
        estado_curaduria=PerfilMaestro.Estado.OBSERVADO
    )
    aprobados = PerfilMaestro.objects.filter(
        estado_curaduria=PerfilMaestro.Estado.APROBADO
    )
    rechazados = PerfilMaestro.objects.filter(
        estado_curaduria=PerfilMaestro.Estado.RECHAZADO
    )
    suspendidos = PerfilMaestro.objects.filter(
        estado_curaduria=PerfilMaestro.Estado.SUSPENDIDO
    )

    if estado_filtro in PerfilMaestro.Estado.values:
        perfiles = perfiles.filter(estado_curaduria=estado_filtro)

    context = {
        "rol": rol,
        "usuario": request.user,
        "perfiles": perfiles.order_by("-creado_en"),
        "estado_filtro": estado_filtro,
        "pendientes": pendientes,
        "observados": observados,
        "aprobados": aprobados,
        "rechazados": rechazados,
        "suspendidos": suspendidos,
    }
    return render(request, "accounts/moder_curaduria.html", context)


@login_required
@require_POST
def cambiar_estado_maestro(request, maestro_id, accion):
    _requiere_moderador(request)
    perfil = get_object_or_404(PerfilMaestro, pk=maestro_id)

    accion = accion.lower()
    estado_actual = perfil.estado_curaduria
    motivo = request.POST.get("motivo", "").strip()

    acciones_permitidas = {
        PerfilMaestro.Estado.PENDIENTE: {"aprobar", "observar", "rechazar", "eliminar"},
        PerfilMaestro.Estado.OBSERVADO: {"aprobar", "observar", "rechazar", "eliminar"},
        PerfilMaestro.Estado.APROBADO: {"suspender"},
        PerfilMaestro.Estado.RECHAZADO: {"aprobar", "observar", "eliminar"},
        PerfilMaestro.Estado.SUSPENDIDO: {"reintegrar", "eliminar"},
    }

    acciones_con_motivo = {"observar", "rechazar", "suspender", "eliminar"}

    if accion in acciones_con_motivo and not motivo:
        messages.error(
            request,
            "Debes indicar un motivo o detalle para observar, rechazar, suspender o eliminar.",
        )
        return redirect("detalle_postulante", maestro_id=perfil.pk)

    if accion not in acciones_permitidas.get(estado_actual, set()):
        messages.error(
            request,
            "Esa acción no está permitida para el estado actual del postulante.",
        )
        return redirect("detalle_postulante", maestro_id=perfil.pk)

    if accion in {"aprobar", "reintegrar"}:
        if perfil.requiere_sec() and not perfil.tiene_sec_vigente():
            messages.error(
                request,
                "No se puede aprobar: el oficio de gas o electricidad requiere licencia SEC vigente.",
            )
            return redirect("detalle_postulante", maestro_id=perfil.pk)
        if not perfil.tiene_antecedentes_vigentes():
            messages.error(
                request,
                "No se puede aprobar: el certificado de antecedentes está vencido.",
            )
            return redirect("detalle_postulante", maestro_id=perfil.pk)

        perfil.estado_curaduria = PerfilMaestro.Estado.APROBADO
        perfil.activo = True
        perfil.motivo_curaduria = motivo
        perfil.save(update_fields=["estado_curaduria", "activo", "motivo_curaduria"])
        perfil.licencias.filter(vigente=True).update(verificada_en=timezone.now())

        altiro_perfil = getattr(perfil.usuario, "perfil_altiro", None)
        if altiro_perfil and altiro_perfil.rol == Usuario.Rol.CLIENTE:
            altiro_perfil.rol = Usuario.Rol.MAESTRO
            altiro_perfil.save(update_fields=["rol"])

        EventoAuditoria.objects.create(
            actor=request.user,
            accion=accion,
            entidad="PerfilMaestro",
            entidad_id=perfil.pk,
            datos={"motivo": motivo, "estado": perfil.estado_curaduria},
        )
        notificar_decision_curaduria(
            perfil, estado_label="Aprobado y habilitado", motivo=motivo
        )
        messages.success(
            request,
            "Maestro reintegrado y habilitado."
            if accion == "reintegrar"
            else "Maestro aprobado y habilitado en el catálogo.",
        )
        return redirect(
            f"{reverse('admin_curaduria')}?estado={PerfilMaestro.Estado.APROBADO}"
        )

    if accion == "observar":
        perfil.estado_curaduria = PerfilMaestro.Estado.OBSERVADO
        perfil.activo = False
        perfil.motivo_curaduria = motivo
        perfil.save(update_fields=["estado_curaduria", "activo", "motivo_curaduria"])
        EventoAuditoria.objects.create(
            actor=request.user,
            accion="observar",
            entidad="PerfilMaestro",
            entidad_id=perfil.pk,
            datos={"motivo": motivo, "estado": perfil.estado_curaduria},
        )
        notificar_decision_curaduria(
            perfil, estado_label="Observado (requiere corrección)", motivo=motivo
        )
        messages.info(request, "Postulación marcada como observada y notificada.")
        return redirect(
            f"{reverse('admin_curaduria')}?estado={PerfilMaestro.Estado.OBSERVADO}"
        )

    if accion == "rechazar":
        perfil.estado_curaduria = PerfilMaestro.Estado.RECHAZADO
        perfil.activo = False
        perfil.motivo_curaduria = motivo
        perfil.save(update_fields=["estado_curaduria", "activo", "motivo_curaduria"])
        EventoAuditoria.objects.create(
            actor=request.user,
            accion="rechazar",
            entidad="PerfilMaestro",
            entidad_id=perfil.pk,
            datos={"motivo": motivo, "estado": perfil.estado_curaduria},
        )
        notificar_decision_curaduria(
            perfil, estado_label="Rechazado", motivo=motivo
        )
        messages.info(request, "Postulación rechazada y notificada.")
        return redirect(
            f"{reverse('admin_curaduria')}?estado={PerfilMaestro.Estado.RECHAZADO}"
        )

    if accion == "suspender":
        perfil.estado_curaduria = PerfilMaestro.Estado.SUSPENDIDO
        perfil.activo = False
        perfil.motivo_curaduria = motivo
        perfil.save(update_fields=["estado_curaduria", "activo", "motivo_curaduria"])
        EventoAuditoria.objects.create(
            actor=request.user,
            accion="suspender",
            entidad="PerfilMaestro",
            entidad_id=perfil.pk,
            datos={"motivo": motivo, "estado": perfil.estado_curaduria},
        )
        notificar_decision_curaduria(
            perfil, estado_label="Suspendido", motivo=motivo
        )
        messages.warning(request, "Maestro suspendido y notificado.")
        return redirect(
            f"{reverse('admin_curaduria')}?estado={PerfilMaestro.Estado.SUSPENDIDO}"
        )

    # accion == "eliminar"
    EventoAuditoria.objects.create(
        actor=request.user,
        accion="eliminar",
        entidad="PerfilMaestro",
        entidad_id=perfil.pk,
        datos={"motivo": motivo},
    )
    notificar_decision_curaduria(
        perfil, estado_label="Eliminado de curaduría", motivo=motivo
    )
    perfil.delete()
    messages.success(request, "Postulación eliminada definitivamente.")
    return redirect("admin_curaduria")


@login_required
def detalle_postulante(request, maestro_id):
    _requiere_moderador(request)
    perfil = get_object_or_404(
        PerfilMaestro.objects.select_related("usuario").prefetch_related(
            "licencias", "comunas", "servicios_ofrecidos__servicio"
        ),
        pk=maestro_id,
    )
    estado_filtro = request.GET.get("estado", PerfilMaestro.Estado.PENDIENTE)
    token_carnet = (
        generar_token_documento("carnet", perfil.pk) if perfil.foto_carnet else ""
    )
    token_antecedentes = (
        generar_token_documento("antecedentes", perfil.pk)
        if perfil.certificado_antecedentes
        else ""
    )
    licencias_tokens = [
        {
            "licencia": lic,
            "token": (
                generar_token_documento("licencia", lic.pk) if lic.archivo else ""
            ),
        }
        for lic in perfil.licencias.all()
    ]
    context = {
        "rol": _rol(request),
        "usuario": request.user,
        "perfil": perfil,
        "rut_formateado": formatear_rut(perfil.rut) if perfil.rut else "No registrado",
        "estado_filtro": estado_filtro,
        "token_carnet": token_carnet,
        "token_antecedentes": token_antecedentes,
        "licencias_tokens": licencias_tokens,
    }
    return render(request, "accounts/detalle_postulante.html", context)


@login_required
def ver_documento_privado(request, tipo, doc_id):
    _requiere_moderador(request)
    token = request.GET.get("token", "")
    try:
        _validar_token_documento(token, tipo, doc_id, max_age=300)
    except (BadSignature, SignatureExpired, ValueError):
        return HttpResponseForbidden("Enlace de documento privado inválido o expirado.")

    if tipo == "carnet":
        perfil = get_object_or_404(PerfilMaestro, pk=doc_id)
        archivo = perfil.foto_carnet
    elif tipo == "antecedentes":
        perfil = get_object_or_404(PerfilMaestro, pk=doc_id)
        archivo = perfil.certificado_antecedentes
    elif tipo == "licencia":
        lic = get_object_or_404(Licencia, pk=doc_id)
        archivo = lic.archivo
    else:
        raise Http404("Tipo de documento desconocido.")

    if not archivo:
        raise Http404("Documento no adjuntado.")

    content_type, _ = mimetypes.guess_type(archivo.name)
    return FileResponse(
        archivo.open("rb"),
        content_type=content_type or "application/octet-stream",
    )


@login_required
def ver_carnet_maestro(request, maestro_id):
    return ver_documento_privado(request, "carnet", maestro_id)


@login_required
def comercial_catalogo(request):
    rol = _requiere_comercial(request)

    if request.method == "POST":
        accion = request.POST.get("accion", "")
        if accion == "crear_comuna":
            nombre = " ".join((request.POST.get("nombre") or "").strip().split())
            region = (request.POST.get("region") or "Biobío").strip()
            codigo_cut = (request.POST.get("codigo_cut") or "").strip()
            if not nombre:
                messages.error(request, "El nombre de la comuna es obligatorio.")
            elif Comuna.objects.filter(nombre__iexact=nombre).exists():
                messages.error(request, "Ya existe una comuna con ese nombre.")
            else:
                com = Comuna.objects.create(
                    nombre=nombre, region=region or "Biobío", codigo_cut=codigo_cut
                )
                EventoAuditoria.objects.create(
                    actor=request.user,
                    accion="comercial_crear_comuna",
                    entidad="Comuna",
                    entidad_id=com.pk,
                    datos={"nombre": com.nombre, "codigo_cut": com.codigo_cut},
                )
                messages.success(request, f"Comuna '{com.nombre}' agregada al catálogo.")

        elif accion == "toggle_comuna":
            com = get_object_or_404(Comuna, pk=request.POST.get("comuna_id"))
            com.activa = not com.activa
            com.save(update_fields=["activa"])
            EventoAuditoria.objects.create(
                actor=request.user,
                accion="comercial_toggle_comuna",
                entidad="Comuna",
                entidad_id=com.pk,
                datos={"activa": com.activa},
            )
            messages.info(request, f"Estado de comuna '{com.nombre}' actualizado.")

        elif accion == "crear_servicio":
            nombre = " ".join((request.POST.get("nombre") or "").strip().split())
            descripcion = (request.POST.get("descripcion") or "").strip()
            tarifa_raw = request.POST.get("tarifa_referencial") or "0"
            requiere_sec = request.POST.get("requiere_sec") in ("1", "on", "true")
            comunas_ids = request.POST.getlist("comunas")
            try:
                tarifa = int(tarifa_raw)
                if tarifa < 0:
                    raise ValueError()
            except ValueError:
                messages.error(request, "La tarifa referencial debe ser un número entero >= 0.")
                return redirect("comercial_catalogo")

            if not nombre:
                messages.error(request, "El nombre del servicio es obligatorio.")
            elif Servicio.objects.filter(nombre__iexact=nombre).exists():
                messages.error(request, "Ya existe un servicio con ese nombre.")
            else:
                srv = Servicio.objects.create(
                    nombre=nombre,
                    descripcion=descripcion,
                    tarifa_referencial=tarifa,
                    requiere_sec=requiere_sec,
                    activo=True,
                )
                if comunas_ids:
                    srv.comunas.set(Comuna.objects.filter(pk__in=comunas_ids))
                EventoAuditoria.objects.create(
                    actor=request.user,
                    accion="comercial_crear_servicio",
                    entidad="Servicio",
                    entidad_id=srv.pk,
                    datos={"nombre": srv.nombre, "requiere_sec": srv.requiere_sec},
                )
                messages.success(request, f"Servicio '{srv.nombre}' agregado.")

        elif accion == "toggle_servicio":
            srv = get_object_or_404(Servicio, pk=request.POST.get("servicio_id"))
            srv.activo = not srv.activo
            srv.save(update_fields=["activo"])
            EventoAuditoria.objects.create(
                actor=request.user,
                accion="comercial_toggle_servicio",
                entidad="Servicio",
                entidad_id=srv.pk,
                datos={"activo": srv.activo},
            )
            messages.info(request, f"Servicio '{srv.nombre}' actualizado.")

        return redirect("comercial_catalogo")

    context = {
        "rol": rol,
        "usuario": request.user,
        "comunas": Comuna.objects.order_by("nombre"),
        "servicios": Servicio.objects.prefetch_related("comunas").order_by("nombre"),
        "reclamos": ReclamoEvaluacion.objects.select_related(
            "evaluacion", "evaluacion__maestro", "autor"
        )[:10],
    }
    return render(request, "accounts/comercial_catalogo.html", context)


@login_required
def cuenta_seguridad(request):
    rol = _rol(request)
    altiro = getattr(request.user, "perfil_altiro", None)
    comunas = Comuna.objects.filter(activa=True).order_by("nombre")

    if request.method == "POST":
        accion = request.POST.get("accion", "perfil")
        if accion == "perfil":
            telefono = (request.POST.get("telefono") or "").strip()
            comuna_id = request.POST.get("comuna_id")
            if altiro:
                altiro.telefono = telefono
                if comuna_id:
                    com = Comuna.objects.filter(pk=comuna_id, activa=True).first()
                    if com:
                        altiro.comuna_oficial = com
                        altiro.comuna = com.nombre
                altiro.save()
                messages.success(request, "Datos de contacto actualizados.")
        elif accion == "password":
            actual = request.POST.get("current_password") or ""
            nueva = request.POST.get("new_password") or ""
            confirm = request.POST.get("confirm_password") or ""
            if not request.user.check_password(actual):
                messages.error(request, "La contraseña actual no es correcta.")
            elif nueva != confirm:
                messages.error(request, "La nueva contraseña y su confirmación no coinciden.")
            else:
                try:
                    validate_password(nueva, user=request.user)
                except ValidationError as exc:
                    for err in exc.messages:
                        messages.error(request, err)
                else:
                    request.user.set_password(nueva)
                    request.user.save(update_fields=["password"])
                    update_session_auth_hash(request, request.user)
                    notificar_seguridad_cuenta(
                        request.user, tipo="cambio", enlace="/cuenta/seguridad/"
                    )
                    EventoAuditoria.objects.create(
                        actor=request.user,
                        accion="cambio_password_perfil",
                        entidad="User",
                        entidad_id=request.user.pk,
                        datos={},
                    )
                    messages.success(
                        request, "Contraseña actualizada y notificación enviada a tu correo."
                    )
        return redirect("cuenta_seguridad")

    return render(
        request,
        "accounts/seguridad.html",
        {
            "rol": rol,
            "usuario": request.user,
            "altiro": altiro,
            "comunas": comunas,
        },
    )