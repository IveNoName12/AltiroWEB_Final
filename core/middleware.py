from datetime import timedelta
from django.utils import timezone

from accounts.models import AvisoSistema
from core.emails import notificar_alerta_vencimiento, notificar_respuesta_maestro_cliente
from masters.models import Licencia, PerfilMaestro
from requests.models import Solicitud


def cerrar_solicitudes_vencidas():
    ahora = timezone.now()
    vencidas = list(
        Solicitud.objects.filter(
            estado=Solicitud.Estado.PENDIENTE,
            fecha_limite_respuesta__isnull=False,
            fecha_limite_respuesta__lt=ahora,
        ).select_related("cliente", "maestro", "maestro__usuario", "servicio", "comuna", "bloque")
    )
    for sol in vencidas:
        sol.estado = Solicitud.Estado.VENCIDA
        sol.motivo_cierre = "Solicitud vencida automáticamente sin respuesta dentro del plazo."
        sol.save(update_fields=["estado", "motivo_cierre", "actualizada_en"])
        if sol.bloque and sol.bloque.reservado:
            sol.bloque.reservado = False
            sol.bloque.save(update_fields=["reservado"])
        notificar_respuesta_maestro_cliente(sol)
    return len(vencidas)


def verificar_documentos_por_vencer():
    hoy = timezone.localdate()
    limite_30 = hoy + timedelta(days=30)
    alertas_enviadas = 0

    licencias_por_vencer = Licencia.objects.filter(
        vigente=True,
        aviso_30_enviado=False,
        vence_el__lte=limite_30,
    ).select_related("maestro", "maestro__usuario")

    for lic in licencias_por_vencer:
        vencido = lic.vence_el < hoy
        notificar_alerta_vencimiento(
            lic.maestro,
            tipo_doc=f"{lic.get_tipo_display()} {lic.numero}",
            vence_el=lic.vence_el,
            vencido=vencido,
        )
        AvisoSistema.objects.create(
            usuario=lic.maestro.usuario,
            destinatario_rol="maestro",
            titulo=f"Licencia {lic.numero} {'vencida' if vencido else 'por vencer'}",
            mensaje=(
                f"Tu {lic.get_tipo_display()} {lic.numero} vence el {lic.vence_el:%d/%m/%Y}. "
                "Renueva el documento para mantener tus oficios regulados visibles."
            ),
        )
        if vencido:
            lic.vigente = False
        lic.aviso_30_enviado = True
        lic.save(update_fields=["vigente", "aviso_30_enviado"])
        alertas_enviadas += 1

    perfiles_antecedentes = PerfilMaestro.objects.filter(
        aviso_antecedentes_enviado=False,
        antecedentes_vence_el__isnull=False,
        antecedentes_vence_el__lte=limite_30,
    ).select_related("usuario")

    for perfil in perfiles_antecedentes:
        vencido = perfil.antecedentes_vence_el < hoy
        notificar_alerta_vencimiento(
            perfil,
            tipo_doc="Certificado de antecedentes",
            vence_el=perfil.antecedentes_vence_el,
            vencido=vencido,
        )
        AvisoSistema.objects.create(
            usuario=perfil.usuario,
            destinatario_rol="maestro",
            titulo="Certificado de antecedentes por vencer" if not vencido else "Certificado de antecedentes vencido",
            mensaje=(
                f"Tu certificado de antecedentes vence el {perfil.antecedentes_vence_el:%d/%m/%Y}. "
                "Actualiza el documento para mantener tu perfil habilitado."
            ),
        )
        perfil.aviso_antecedentes_enviado = True
        perfil.save(update_fields=["aviso_antecedentes_enviado"])
        alertas_enviadas += 1

    return alertas_enviadas


class AlTiroMaintenanceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith(("/solicitudes", "/dashboard", "/buscarMaestros")):
            cerrar_solicitudes_vencidas()
        if request.path.startswith("/dashboard"):
            verificar_documentos_por_vencer()
        return self.get_response(request)
