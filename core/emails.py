import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils.html import escape

from core.models import CorreoBuzon

logger = logging.getLogger(__name__)


def enviar_correo_altiro(
    *,
    evento: str,
    destinatario: str,
    asunto: str,
    cuerpo_texto: str,
    enlace_relativo: str = "/dashboard/",
    titulo_html: str = "",
):
    destinatario_limpio = (destinatario or "").strip().lower()
    if not destinatario_limpio:
        return None

    titulo = titulo_html or asunto
    parrafos = "".join(
        f"<p style='margin:0 0 10px;color:#1e293b;font-size:15px;line-height:1.5;'>{escape(linea)}</p>"
        for linea in cuerpo_texto.splitlines()
        if linea.strip()
    )
    cuerpo_html = (
        "<div style='font-family:Arial,sans-serif;max-width:600px;margin:0 auto;"
        "padding:24px;border:1px solid #e2e8f0;border-radius:12px;background:#ffffff;'>"
        "<p style='margin:0 0 8px;font-size:12px;font-weight:700;color:#1769e0;"
        "text-transform:uppercase;letter-spacing:.06em;'>AlTiro Servicios</p>"
        f"<h2 style='margin:0 0 16px;color:#0f172a;font-size:20px;'>{escape(titulo)}</h2>"
        f"{parrafos}"
        f"<p style='margin:18px 0 0;'><a href='{escape(enlace_relativo)}' "
        "style='display:inline-block;background:#1769e0;color:#ffffff;"
        "text-decoration:none;padding:10px 18px;border-radius:8px;font-weight:700;'>"
        "Abrir en AlTiro</a></p>"
        "<p style='margin:16px 0 0;font-size:12px;color:#64748b;'>"
        "Este mensaje requiere sesión iniciada en AlTiro. Sin archivos adjuntos.</p>"
        "</div>"
    )

    msg = EmailMultiAlternatives(
        subject=asunto,
        body=cuerpo_texto,
        from_email=getattr(
            settings, "DEFAULT_FROM_EMAIL", "AlTiro Servicios <no-reply@altiro.cl>"
        ),
        to=[destinatario_limpio],
    )
    msg.attach_alternative(cuerpo_html, "text/html")
    try:
        msg.send(fail_silently=False)
    except Exception as exc:
        logger.warning(
            "No se pudo despachar correo externo (%s -> %s): %s",
            evento,
            destinatario_limpio,
            exc,
        )

    return CorreoBuzon.objects.create(
        evento=evento,
        destinatario=destinatario_limpio,
        asunto=asunto,
        cuerpo_texto=cuerpo_texto,
        cuerpo_html=cuerpo_html,
        adjuntos_count=0,
    )


def notificar_nueva_solicitud_maestro(solicitud):
    if not solicitud.maestro or not solicitud.maestro.usuario.email:
        return None
    enlace = f"/solicitudes/{solicitud.pk}/"
    horario = (
        f"{solicitud.bloque.inicio:%d/%m/%Y %H:%M} - {solicitud.bloque.fin:%H:%M}"
        if solicitud.bloque
        else "Horario por coordinar"
    )
    cuerpo = (
        f"Hola {solicitud.maestro.usuario.first_name or solicitud.maestro.usuario.username},\n"
        f"Recibiste una nueva solicitud #{solicitud.pk} para el servicio {solicitud.servicio.nombre} "
        f"en la comuna de {solicitud.comuna.nombre}.\n"
        f"Bloque horario solicitado: {horario}.\n"
        f"Tarifa publicada: ${solicitud.precio_publicado}.\n"
        "Por privacidad, los datos de contacto y dirección del cliente se muestran solo después de aceptar la solicitud.\n"
        f"Ingresa con tu sesión para responder antes del vencimiento: {enlace}"
    )
    return enviar_correo_altiro(
        evento="nueva_solicitud_maestro",
        destinatario=solicitud.maestro.usuario.email,
        asunto=f"Nueva solicitud #{solicitud.pk}: {solicitud.servicio.nombre} en {solicitud.comuna.nombre}",
        cuerpo_texto=cuerpo,
        enlace_relativo=enlace,
        titulo_html=f"Nueva solicitud #{solicitud.pk}",
    )


def notificar_respuesta_maestro_cliente(solicitud, *, detalle_extra: str = ""):
    if not solicitud.cliente.email:
        return None
    enlace = f"/solicitudes/{solicitud.pk}/"
    maestro_nombre = (
        solicitud.maestro.usuario.get_full_name() or solicitud.maestro.usuario.username
        if solicitud.maestro
        else "el maestro asignado"
    )
    estado_texto = solicitud.get_estado_display()
    motivo = f"\nMotivo: {solicitud.motivo_cierre}" if solicitud.motivo_cierre else ""
    extra = f"\n{detalle_extra}" if detalle_extra else ""
    cuerpo = (
        f"Hola {solicitud.cliente.first_name or solicitud.cliente.username},\n"
        f"Tu solicitud #{solicitud.pk} ({solicitud.servicio.nombre} en {solicitud.comuna.nombre}) "
        f"con {maestro_nombre} cambió al estado: {estado_texto}.{motivo}{extra}\n"
        f"Revisa el detalle en la plataforma: {enlace}"
    )
    return enviar_correo_altiro(
        evento="respuesta_maestro_cliente",
        destinatario=solicitud.cliente.email,
        asunto=f"Actualización solicitud #{solicitud.pk}: {estado_texto}",
        cuerpo_texto=cuerpo,
        enlace_relativo=enlace,
        titulo_html=f"Solicitud #{solicitud.pk}: {estado_texto}",
    )


def notificar_mensaje_chat(solicitud, autor, contenido: str):
    enlace = f"/solicitudes/{solicitud.pk}/"
    if autor.pk == solicitud.cliente_id:
        destinatario = (
            solicitud.maestro.usuario.email if solicitud.maestro else ""
        )
        rol_remitente = "el cliente"
    else:
        destinatario = solicitud.cliente.email
        rol_remitente = "el maestro"

    if not destinatario:
        return None

    extracto = (contenido or "").strip()[:140]
    cuerpo = (
        f"Tienes un nuevo mensaje de {rol_remitente} en la solicitud #{solicitud.pk} "
        f"({solicitud.servicio.nombre}).\n"
        f"Extracto: \"{extracto}\"\n"
        f"Responde directamente en el chat privado: {enlace}"
    )
    return enviar_correo_altiro(
        evento="mensaje_chat",
        destinatario=destinatario,
        asunto=f"Nuevo mensaje en solicitud #{solicitud.pk}",
        cuerpo_texto=cuerpo,
        enlace_relativo=enlace,
        titulo_html=f"Nuevo mensaje en solicitud #{solicitud.pk}",
    )


def notificar_precio_final_propuesto(orden):
    if not orden.cliente.email:
        return None
    enlace = f"/solicitudes/{orden.solicitud_id}/"
    cuerpo = (
        f"Hola {orden.cliente.first_name or orden.cliente.username},\n"
        f"El maestro propuso el precio final para la orden #{orden.pk} ({orden.solicitud.servicio.nombre}).\n"
        f"Precio publicado inicial: ${orden.monto}\n"
        f"Precio final propuesto: ${orden.precio_final_propuesto}\n"
        f"Ingresa con tu sesión para aprobar u objetar el monto: {enlace}"
    )
    return enviar_correo_altiro(
        evento="precio_final_propuesto",
        destinatario=orden.cliente.email,
        asunto=f"Precio final propuesto en orden #{orden.pk}: ${orden.precio_final_propuesto}",
        cuerpo_texto=cuerpo,
        enlace_relativo=enlace,
        titulo_html=f"Revisa el precio final de la orden #{orden.pk}",
    )


def notificar_precio_final_resuelto(orden, *, aprobado: bool, motivo: str = ""):
    if not orden.maestro.usuario.email:
        return None
    enlace = f"/solicitudes/{orden.solicitud_id}/"
    decision = "aprobado" if aprobado else "objetado"
    motivo_txt = f"\nMotivo del cliente: {motivo}" if motivo else ""
    cuerpo = (
        f"Hola {orden.maestro.usuario.first_name or orden.maestro.usuario.username},\n"
        f"El cliente ha {decision} el precio final de la orden #{orden.pk} "
        f"(${orden.precio_final_propuesto}).{motivo_txt}\n"
        f"Revisa el estado actualizado en: {enlace}"
    )
    return enviar_correo_altiro(
        evento="precio_final_resuelto",
        destinatario=orden.maestro.usuario.email,
        asunto=f"Precio final {decision} en orden #{orden.pk}",
        cuerpo_texto=cuerpo,
        enlace_relativo=enlace,
        titulo_html=f"Precio final {decision} (Orden #{orden.pk})",
    )


def notificar_decision_curaduria(perfil, *, estado_label: str, motivo: str = ""):
    if not perfil.usuario.email:
        return None
    enlace = "/dashboard/" if perfil.estado_curaduria == "aprobado" else "/ofrecerServicios/"
    motivo_txt = f"\nObservación / Motivo: {motivo}" if motivo else ""
    cuerpo = (
        f"Hola {perfil.usuario.first_name or perfil.usuario.username},\n"
        f"El estado de tu postulación como maestro en AlTiro fue actualizado a: {estado_label}.{motivo_txt}\n"
        f"Revisa tu panel o corrige tus documentos en: {enlace}"
    )
    return enviar_correo_altiro(
        evento="decision_curaduria",
        destinatario=perfil.usuario.email,
        asunto=f"Resultado de curaduría AlTiro: {estado_label}",
        cuerpo_texto=cuerpo,
        enlace_relativo=enlace,
        titulo_html=f"Estado de postulación: {estado_label}",
    )


def notificar_alerta_vencimiento(perfil, *, tipo_doc: str, vence_el, vencido: bool):
    if not perfil.usuario.email:
        return None
    enlace = "/dashboard/"
    estado_doc = "VENCIDO" if vencido else "por vencer en menos de 30 días"
    cuerpo = (
        f"Hola {perfil.usuario.first_name or perfil.usuario.username},\n"
        f"Tu documento '{tipo_doc}' figura {estado_doc} (fecha de vigencia: {vence_el:%d/%m/%Y}).\n"
        "Si el documento vence, los oficios asociados dejan de mostrarse en el catálogo público hasta que los renueves.\n"
        f"Actualiza tu documentación en: {enlace}"
    )
    return enviar_correo_altiro(
        evento="alerta_vencimiento_documento",
        destinatario=perfil.usuario.email,
        asunto=f"Aviso de vigencia ({tipo_doc}): {estado_doc}",
        cuerpo_texto=cuerpo,
        enlace_relativo=enlace,
        titulo_html=f"Vigencia de {tipo_doc}",
    )


def notificar_seguridad_cuenta(user, *, tipo: str, enlace: str = "/login/", minutos: int = 60):
    if not user.email:
        return None
    if tipo == "recuperacion":
        asunto = "Recuperación de contraseña en AlTiro"
        cuerpo = (
            f"Hola {user.first_name or user.username},\n"
            "Recibimos una solicitud para restablecer tu contraseña en AlTiro.\n"
            f"Usa el siguiente enlace de un solo uso (válido por {minutos} minutos): {enlace}\n"
            "Si no solicitaste este cambio, ignora este mensaje."
        )
    else:
        asunto = "Confirmación de cambio de contraseña en AlTiro"
        cuerpo = (
            f"Hola {user.first_name or user.username},\n"
            "Tu contraseña de AlTiro fue actualizada correctamente.\n"
            "Si no reconoces esta acción, contacta de inmediato al soporte de AlTiro."
        )
    return enviar_correo_altiro(
        evento="seguridad_cuenta",
        destinatario=user.email,
        asunto=asunto,
        cuerpo_texto=cuerpo,
        enlace_relativo=enlace,
        titulo_html=asunto,
    )
