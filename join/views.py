from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import redirect, render

from accounts.models import AvisoSistema, Usuario
from audit.models import EventoAuditoria
from catalog.models import Comuna, Servicio
from masters.models import Licencia, MaestroServicio, PerfilMaestro
from masters.utils import es_pasaporte, extraer_numero_documento, formatear_rut
from .forms import PostulacionMaestroForm


@login_required
def join(request):
    perfil_existente = PerfilMaestro.objects.filter(usuario=request.user).first()
    estado_actual = perfil_existente.estado_curaduria if perfil_existente else ""
    postulacion_pendiente = estado_actual == PerfilMaestro.Estado.PENDIENTE
    ya_aprobado = bool(perfil_existente and estado_actual == PerfilMaestro.Estado.APROBADO and perfil_existente.activo)

    servicios = Servicio.objects.filter(activo=True).order_by("nombre")
    comunas = Comuna.objects.filter(activa=True).order_by("nombre")
    total_maestros = PerfilMaestro.objects.filter(
        estado_curaduria=PerfilMaestro.Estado.APROBADO, activo=True
    ).count()

    licencia_sec = (
        perfil_existente.licencias.filter(tipo="sec").order_by("-vence_el").first()
        if perfil_existente
        else None
    )
    doc_flags = {
        "tiene_carne": bool(perfil_existente and perfil_existente.foto_carnet),
        "tiene_antecedentes": bool(
            perfil_existente and perfil_existente.certificado_antecedentes
        ),
        "tiene_sec": bool(licencia_sec and licencia_sec.archivo),
    }

    if request.method == "POST":
        if postulacion_pendiente or ya_aprobado:
            messages.info(
                request,
                "Ya tienes una postulación activa o aprobada registrada.",
            )
            return redirect("join")

        form = PostulacionMaestroForm(
            request.POST, request.FILES, perfil_existente=perfil_existente
        )
        if not form.is_valid():
            return render(
                request,
                "join/join.html",
                {
                    "perfil": perfil_existente,
                    "form": form,
                    "form_data": request.POST,
                    "servicios": servicios,
                    "comunas": comunas,
                    "selected_servicios": [
                        str(s) for s in request.POST.getlist("servicios")
                    ],
                    "selected_comunas": [
                        str(c) for c in request.POST.getlist("comunas")
                    ],
                    "postulacion_pendiente": postulacion_pendiente,
                    "ya_aprobado": ya_aprobado,
                    "total_maestros": total_maestros,
                    **doc_flags,
                },
            )

        data = form.cleaned_data
        descripcion_base = (data.get("descripcion") or "").strip()
        etiqueta_doc = "Pasaporte" if es_pasaporte(data["rut"]) else "RUT"
        doc_display = extraer_numero_documento(data["rut"])
        resumen_contacto = (
            f"Postulante: {data['nombre']} {data['apellido']} | "
            f"{etiqueta_doc}: {doc_display} | "
            f"Teléfono: {data['telefono']} | "
            f"Correo: {data['correo']} | "
            f"Dirección: {data['direccion']}"
        )
        descripcion_completa = (
            f"{descripcion_base}\n\n{resumen_contacto}"
            if descripcion_base
            else resumen_contacto
        )

        with transaction.atomic():
            if perfil_existente:
                perfil = perfil_existente
                perfil.rut = data["rut"]
                perfil.especialidad = data["especialidad"]
                perfil.descripcion = descripcion_completa
                perfil.tarifa_base = data["tarifa_base"]
                perfil.antecedentes_vence_el = data["antecedentes_vence_el"]
                perfil.aviso_antecedentes_enviado = False
                perfil.estado_curaduria = PerfilMaestro.Estado.PENDIENTE
                perfil.motivo_curaduria = ""
                perfil.activo = False
                if data.get("foto_carne"):
                    perfil.foto_carnet = data["foto_carne"]
                if data.get("certificado_antecedentes"):
                    perfil.certificado_antecedentes = data["certificado_antecedentes"]
                perfil.save()
            else:
                perfil = PerfilMaestro.objects.create(
                    usuario=request.user,
                    rut=data["rut"],
                    especialidad=data["especialidad"],
                    descripcion=descripcion_completa,
                    tarifa_base=data["tarifa_base"],
                    foto_carnet=data["foto_carne"],
                    certificado_antecedentes=data["certificado_antecedentes"],
                    antecedentes_vence_el=data["antecedentes_vence_el"],
                    estado_curaduria=PerfilMaestro.Estado.PENDIENTE,
                    activo=False,
                )

            perfil.comunas.set(data["comunas"])

            for srv in data["servicios"]:
                MaestroServicio.objects.update_or_create(
                    maestro=perfil,
                    servicio=srv,
                    defaults={"precio": data["tarifa_base"], "activo": True},
                )

            if data.get("sec_numero") and data.get("sec_vence_el"):
                defaults_sec = {
                    "clase": (data.get("sec_clase") or "").strip(),
                    "vence_el": data["sec_vence_el"],
                    "vigente": True,
                    "aviso_30_enviado": False,
                }
                if data.get("archivo_sec"):
                    defaults_sec["archivo"] = data["archivo_sec"]
                Licencia.objects.update_or_create(
                    maestro=perfil,
                    tipo=Licencia.Tipo.SEC,
                    numero=data["sec_numero"].strip(),
                    defaults=defaults_sec,
                )

            altiro_user = getattr(request.user, "perfil_altiro", None)
            if altiro_user:
                altiro_user.telefono = data["telefono"]
                altiro_user.save(update_fields=["telefono"])

            EventoAuditoria.objects.create(
                actor=request.user,
                accion="postulacion_maestro_enviada",
                entidad="PerfilMaestro",
                entidad_id=perfil.pk,
                datos={"rut": data["rut"], "especialidad": data["especialidad"]},
            )
            AvisoSistema.objects.create(
                destinatario_rol=Usuario.Rol.CURADOR,
                titulo=f"Nueva postulación: {data['nombre']} {data['apellido']}",
                mensaje=f"Especialidad: {data['especialidad']} ({etiqueta_doc} {doc_display}). Pendiente de revisión.",
            )

        messages.success(
            request,
            "Tu postulación fue enviada correctamente y quedó en estado pendiente de revisión.",
        )
        return redirect("join")

    altiro_user = getattr(request.user, "perfil_altiro", None)
    descripcion_inicial = ""
    if perfil_existente and perfil_existente.descripcion:
        descripcion_inicial = perfil_existente.descripcion.split("\n\nPostulante:")[0].strip()
        if descripcion_inicial.startswith("Postulante:"):
            descripcion_inicial = ""

    initial_data = {
        "nombre": request.user.first_name,
        "apellido": request.user.last_name,
        "correo": request.user.email,
        "telefono": altiro_user.telefono if altiro_user else "",
        "tipo_documento": (
            "pasaporte"
            if perfil_existente and es_pasaporte(perfil_existente.rut)
            else "rut"
        ),
        "rut": (
            extraer_numero_documento(perfil_existente.rut)
            if perfil_existente and perfil_existente.rut
            else ""
        ),
        "especialidad": perfil_existente.especialidad if perfil_existente else "",
        "tarifa_base": int(perfil_existente.tarifa_base) if perfil_existente and perfil_existente.tarifa_base else 25000,
        "descripcion": descripcion_inicial,
        "antecedentes_vence_el": (
            perfil_existente.antecedentes_vence_el.isoformat()
            if perfil_existente and perfil_existente.antecedentes_vence_el
            else ""
        ),
        "sec_clase": licencia_sec.clase if licencia_sec else "",
        "sec_numero": licencia_sec.numero if licencia_sec else "",
        "sec_vence_el": (
            licencia_sec.vence_el.isoformat()
            if licencia_sec and licencia_sec.vence_el
            else ""
        ),
    }
    selected_servicios = (
        [str(s_id) for s_id in perfil_existente.servicios_ofrecidos.values_list("servicio_id", flat=True)]
        if perfil_existente
        else []
    )
    selected_comunas = (
        [str(c_id) for c_id in perfil_existente.comunas.values_list("id", flat=True)]
        if perfil_existente
        else []
    )

    return render(
        request,
        "join/join.html",
        {
            "perfil": perfil_existente,
            "form": PostulacionMaestroForm(perfil_existente=perfil_existente),
            "form_data": initial_data,
            "servicios": servicios,
            "comunas": comunas,
            "selected_servicios": selected_servicios,
            "selected_comunas": selected_comunas,
            "postulacion_pendiente": postulacion_pendiente,
            "ya_aprobado": ya_aprobado,
            "total_maestros": total_maestros,
            **doc_flags,
        },
    )