import io
import json
import time
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.mail import EmailMultiAlternatives
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import PasswordResetToken, Usuario
from accounts.views import generar_token_documento
from catalog.models import Comuna, Servicio
from core.mail_backends import MailtrapAPIEmailBackend
from core.middleware import cerrar_solicitudes_vencidas, verificar_documentos_por_vencer
from core.models import CorreoBuzon
from masters.models import Licencia, MaestroServicio, PerfilMaestro
from masters.utils import normalizar_rut, texto_requiere_sec, validar_rut
from requests.models import Evaluacion, Orden, Solicitud
from scheduling.models import BloqueDisponibilidad

User = get_user_model()


def _crear_imagen_prueba(nombre="carnet.png"):
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), color=(30, 100, 200)).save(buf, format="PNG")
    return SimpleUploadedFile(nombre, buf.getvalue(), content_type="image/png")


def _crear_pdf_prueba(nombre="doc.pdf"):
    return SimpleUploadedFile(
        nombre, b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF", content_type="application/pdf"
    )


class AlTiroRubricaTests(TestCase):
    def setUp(self):
        self.concepcion = Comuna.objects.create(
            nombre="Concepción", region="Biobío", codigo_cut="08101"
        )
        self.talcahuano = Comuna.objects.create(
            nombre="Talcahuano", region="Biobío", codigo_cut="08110"
        )
        self.srv_elec = Servicio.objects.create(
            nombre="Electricidad domiciliaria",
            tarifa_referencial=45000,
            requiere_sec=True,
        )
        self.srv_gasf = Servicio.objects.create(
            nombre="Gasfitería",
            tarifa_referencial=30000,
            requiere_sec=False,
        )
        self.srv_elec.comunas.add(self.concepcion, self.talcahuano)
        self.srv_gasf.comunas.add(self.concepcion)

        self.cliente_user = User.objects.create_user(
            username="cliente@test.cl",
            email="cliente@test.cl",
            password="ClaveSegura!2026",
            first_name="Camila",
            last_name="Rojas",
        )
        Usuario.objects.create(
            user=self.cliente_user,
            rol=Usuario.Rol.CLIENTE,
            telefono="912345678",
            comuna_oficial=self.concepcion,
            comuna="Concepción",
        )

        self.maestro_user = User.objects.create_user(
            username="maestro@test.cl",
            email="maestro@test.cl",
            password="ClaveSegura!2026",
            first_name="Carlos",
            last_name="Maestro",
        )
        Usuario.objects.create(
            user=self.maestro_user,
            rol=Usuario.Rol.MAESTRO,
            telefono="987654321",
            comuna_oficial=self.concepcion,
            comuna="Concepción",
        )
        self.maestro_perfil = PerfilMaestro.objects.create(
            usuario=self.maestro_user,
            rut="18456789-K",
            especialidad="Electricista SEC",
            tarifa_base=45000,
            foto_carnet=_crear_imagen_prueba(),
            certificado_antecedentes=_crear_pdf_prueba(),
            antecedentes_vence_el=timezone.localdate() + timedelta(days=90),
            estado_curaduria=PerfilMaestro.Estado.APROBADO,
            activo=True,
        )
        self.maestro_perfil.comunas.add(self.concepcion)
        MaestroServicio.objects.create(
            maestro=self.maestro_perfil,
            servicio=self.srv_elec,
            precio=42000,
            modalidad=MaestroServicio.Modalidad.POR_TRABAJO,
        )
        MaestroServicio.objects.create(
            maestro=self.maestro_perfil,
            servicio=self.srv_gasf,
            precio=30000,
            modalidad=MaestroServicio.Modalidad.POR_TRABAJO,
        )
        self.lic_sec = Licencia.objects.create(
            maestro=self.maestro_perfil,
            tipo=Licencia.Tipo.SEC,
            clase="Clase A",
            numero="SEC-TEST-01",
            vence_el=timezone.localdate() + timedelta(days=180),
            archivo=_crear_pdf_prueba("sec.pdf"),
            vigente=True,
        )

        self.curador_user = User.objects.create_user(
            username="curador@test.cl",
            email="curador@test.cl",
            password="ClaveSegura!2026",
            first_name="Ana",
            last_name="Curadora",
        )
        Usuario.objects.create(user=self.curador_user, rol=Usuario.Rol.CURADOR)

        self.comercial_user = User.objects.create_user(
            username="comercial@test.cl",
            email="comercial@test.cl",
            password="ClaveSegura!2026",
            first_name="Luis",
            last_name="Comercial",
        )
        Usuario.objects.create(
            user=self.comercial_user, rol=Usuario.Rol.ADMIN_COMERCIAL
        )

    def test_rut_y_regex_sec_sin_falso_positivo_gasfiteria(self):
        self.assertTrue(validar_rut("18.456.789-k"))
        self.assertEqual(normalizar_rut("18.456.789-k"), "18456789-K")
        self.assertFalse(validar_rut("18.456.789-0"))
        self.assertFalse(texto_requiere_sec("Gasfitería"))
        self.assertTrue(texto_requiere_sec("Instalación de Gas y Calefont"))
        self.assertTrue(texto_requiere_sec("Electricista domiciliario"))

    def test_registro_fuerza_rol_cliente_y_bloqueo_5_intentos(self):
        c = Client()
        resp = c.post(
            reverse("register"),
            {
                "email": "nuevo@dominio.cl",
                "name": "Diego",
                "lastname": "Soto",
                "telefono": "911223344",
                "comuna_id": self.concepcion.pk,
                "password": "MiPasswordFuerte!2026",
                "confirm_password": "MiPasswordFuerte!2026",
                "rol": "administrador",  # RQ-04 intento de escalación
            },
        )
        self.assertEqual(resp.status_code, 302)
        u = User.objects.get(email="nuevo@dominio.cl")
        self.assertEqual(u.perfil_altiro.rol, Usuario.Rol.CLIENTE)

        for _ in range(5):
            c.post(
                reverse("login"),
                {"email": "nuevo@dominio.cl", "password": "incorrecta"},
            )
        u.perfil_altiro.refresh_from_db()
        self.assertIsNotNone(u.perfil_altiro.locked_until)
        resp_bloqueado = c.post(
            reverse("login"),
            {"email": "nuevo@dominio.cl", "password": "MiPasswordFuerte!2026"},
        )
        self.assertContains(resp_bloqueado, "bloqueada", status_code=200)

    def test_recuperacion_y_restablecimiento_password_evento_8(self):
        c = Client()
        c.post(reverse("recuperar_password"), {"email": "cliente@test.cl"})
        tok = PasswordResetToken.objects.filter(user=self.cliente_user).first()
        self.assertIsNotNone(tok)
        self.assertTrue(
            CorreoBuzon.objects.filter(
                evento="seguridad_cuenta", destinatario="cliente@test.cl"
            ).exists()
        )
        resp = c.post(
            reverse("restablecer_password", args=[tok.token]),
            {
                "password": "NuevaClaveSegura!2026",
                "confirm_password": "NuevaClaveSegura!2026",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.cliente_user.refresh_from_db()
        self.assertTrue(self.cliente_user.check_password("NuevaClaveSegura!2026"))

    def test_buzon_requiere_login_y_solo_muestra_correos_propios(self):
        CorreoBuzon.objects.create(
            evento="nueva_solicitud_maestro",
            destinatario="maestro@test.cl",
            asunto="Solo para maestro",
            cuerpo_texto="Mensaje privado",
        )
        CorreoBuzon.objects.create(
            evento="respuesta_maestro_cliente",
            destinatario="cliente@test.cl",
            asunto="Solo para cliente",
            cuerpo_texto="Mensaje cliente",
        )
        anon = Client()
        self.assertEqual(anon.get(reverse("buzon_correos")).status_code, 302)

        cli = Client()
        cli.force_login(self.cliente_user)
        resp = cli.get(reverse("buzon_correos"))
        self.assertContains(resp, "Solo para cliente")
        self.assertNotContains(resp, "Solo para maestro")

    def test_postulante_pendiente_oculto_y_curaduria_con_motivo_y_docs_firmados(self):
        pend_user = User.objects.create_user(
            username="postulante@test.cl",
            email="postulante@test.cl",
            password="ClaveSegura!2026",
            first_name="Pedro",
            last_name="Oculto",
        )
        Usuario.objects.create(user=pend_user, rol=Usuario.Rol.CLIENTE)
        pend = PerfilMaestro.objects.create(
            usuario=pend_user,
            rut="19876543-0",
            especialidad="Pintura",
            tarifa_base=20000,
            foto_carnet=_crear_imagen_prueba(),
            estado_curaduria=PerfilMaestro.Estado.PENDIENTE,
            activo=False,
        )
        cli = Client()
        cli.force_login(self.cliente_user)
        resp_busqueda = cli.get(reverse("masters"))
        self.assertNotContains(resp_busqueda, "Pedro Oculto")

        # Non-curator cannot access curaduria or private docs
        self.assertEqual(cli.get(reverse("admin_curaduria")).status_code, 403)
        tok = generar_token_documento("carnet", pend.pk)
        self.assertEqual(
            cli.get(
                f"{reverse('ver_documento_privado', args=['carnet', pend.pk])}?token={tok}"
            ).status_code,
            403,
        )

        cur = Client()
        cur.force_login(self.curador_user)
        self.assertEqual(
            cur.get(
                f"{reverse('ver_documento_privado', args=['carnet', pend.pk])}?token={tok}"
            ).status_code,
            200,
        )
        # Observar sin motivo no cambia estado
        cur.post(reverse("cambiar_estado_maestro", args=[pend.pk, "observar"]), {"motivo": ""})
        pend.refresh_from_db()
        self.assertEqual(pend.estado_curaduria, PerfilMaestro.Estado.PENDIENTE)

        # Observar con motivo si cambia y envia evento 6
        cur.post(
            reverse("cambiar_estado_maestro", args=[pend.pk, "observar"]),
            {"motivo": "Carné poco legible"},
        )
        pend.refresh_from_db()
        self.assertEqual(pend.estado_curaduria, PerfilMaestro.Estado.OBSERVADO)
        self.assertTrue(
            CorreoBuzon.objects.filter(
                evento="decision_curaduria", destinatario="postulante@test.cl"
            ).exists()
        )

    def test_vencimiento_sec_oculta_oficios_regulados_y_envia_alerta_30_dias(self):
        self.lic_sec.vence_el = timezone.localdate() + timedelta(days=15)
        self.lic_sec.save(update_fields=["vence_el"])
        alertas = verificar_documentos_por_vencer()
        self.assertGreaterEqual(alertas, 1)
        self.assertTrue(
            CorreoBuzon.objects.filter(
                evento="alerta_vencimiento_documento", destinatario="maestro@test.cl"
            ).exists()
        )

        # Vencida: gasfitería sigue visible, electricidad oculta
        self.lic_sec.vence_el = timezone.localdate() - timedelta(days=1)
        self.lic_sec.vigente = False
        self.lic_sec.save(update_fields=["vence_el", "vigente"])
        visibles = list(
            self.maestro_perfil.servicios_visibles().values_list(
                "servicio__nombre", flat=True
            )
        )
        self.assertIn("Gasfitería", visibles)
        self.assertNotIn("Electricidad domiciliaria", visibles)

    def test_admin_comercial_catalogo_permisos_y_creacion(self):
        cli = Client()
        cli.force_login(self.cliente_user)
        self.assertEqual(cli.get(reverse("comercial_catalogo")).status_code, 403)

        com = Client()
        com.force_login(self.comercial_user)
        com.post(
            reverse("comercial_catalogo"),
            {"accion": "crear_comuna", "nombre": "Coronel", "codigo_cut": "08102"},
        )
        self.assertTrue(Comuna.objects.filter(nombre="Coronel").exists())

    def test_flujo_completo_solicitud_concurrencia_pii_chat_precio_evaluacion(self):
        inicio = datetime.now(tz=ZoneInfo("America/Santiago")).replace(
            hour=15, minute=0, second=0, microsecond=0
        ) + timedelta(days=2)
        bloque = BloqueDisponibilidad.objects.create(
            maestro=self.maestro_perfil,
            inicio=inicio,
            fin=inicio + timedelta(hours=2),
        )
        cli = Client()
        cli.force_login(self.cliente_user)
        resp = cli.post(
            reverse("requests:crear_solicitud"),
            {
                "servicio_id": self.srv_elec.pk,
                "comuna_id": self.concepcion.pk,
                "maestro_id": self.maestro_perfil.pk,
                "bloque_id": bloque.pk,
                "direccion": "Calle Secreta 999",
                "descripcion": "Instalar automático nuevo",
            },
        )
        self.assertEqual(resp.status_code, 302)
        sol = Solicitud.objects.get(descripcion="Instalar automático nuevo")
        self.assertEqual(int(sol.precio_publicado), 42000)

        # Concurrencia RQ-17: segundo cliente intenta reservar el mismo bloque -> 409
        otro_cli_user = User.objects.create_user(
            username="otro@test.cl",
            email="otro@test.cl",
            password="ClaveSegura!2026",
        )
        Usuario.objects.create(user=otro_cli_user, rol=Usuario.Rol.CLIENTE)
        c2 = Client()
        c2.force_login(otro_cli_user)
        resp_conflicto = c2.post(
            reverse("requests:crear_solicitud"),
            {
                "servicio_id": self.srv_elec.pk,
                "comuna_id": self.concepcion.pk,
                "maestro_id": self.maestro_perfil.pk,
                "bloque_id": bloque.pk,
                "direccion": "Otra Calle 1",
                "descripcion": "Segundo intento",
            },
        )
        self.assertEqual(resp_conflicto.status_code, 409)

        # RQ-16: maestro NO ve dirección del cliente mientras esté pendiente
        mae = Client()
        mae.force_login(self.maestro_user)
        resp_pend = mae.get(reverse("requests:pendientes_maestro_json"))
        self.assertEqual(resp_pend.status_code, 200)
        self.assertNotIn("Calle Secreta 999", resp_pend.content.decode("utf-8"))
        resp_det_pend = mae.get(reverse("requests:detalle_solicitud", args=[sol.pk]))
        self.assertNotContains(resp_det_pend, "Calle Secreta 999")

        # Tercer usuario bloqueado (403)
        self.assertEqual(
            c2.get(reverse("requests:detalle_solicitud", args=[sol.pk])).status_code,
            403,
        )

        # Maestro acepta -> libera contacto y crea orden -> chat -> precio final -> evaluación
        mae.post(reverse("requests:responder_solicitud", args=[sol.pk, "aceptar"]))
        resp_det_acep = mae.get(reverse("requests:detalle_solicitud", args=[sol.pk]))
        self.assertContains(resp_det_acep, "Calle Secreta 999")

        cli.post(
            reverse("requests:enviar_mensaje", args=[sol.pk]),
            {"contenido": "Hola maestro, ¿puede a las 15:00?"},
        )
        orden = Orden.objects.get(solicitud=sol)
        mae.post(
            reverse("requests:proponer_precio_final", args=[orden.pk]),
            {"precio_final": 48000, "comentario": "Incluye repuesto certificado"},
        )
        cli.post(
            reverse("requests:resolver_precio_final", args=[orden.pk, "aprobar"])
        )
        orden.refresh_from_db()
        self.assertEqual(orden.estado, Orden.Estado.FINALIZADA)

        # Evaluación única (RQ-22): primera 302, segunda 409
        r_eval1 = cli.post(
            reverse("requests:evaluar_orden", args=[orden.pk]),
            {"nota": 5, "comentario": "Impecable"},
        )
        self.assertEqual(r_eval1.status_code, 302)
        r_eval2 = cli.post(
            reverse("requests:evaluar_orden", args=[orden.pk]),
            {"nota": 4, "comentario": "Duplicada"},
        )
        self.assertEqual(r_eval2.status_code, 409)
        self.assertEqual(Evaluacion.objects.filter(orden=orden).count(), 1)

    def test_cierre_automatico_solicitudes_vencidas_rq18(self):
        sol = Solicitud.objects.create(
            cliente=self.cliente_user,
            maestro=self.maestro_perfil,
            servicio=self.srv_gasf,
            comuna=self.concepcion,
            descripcion="Fuga antigua",
            direccion="Av. Prat 10",
            precio_publicado=30000,
            fecha_limite_respuesta=timezone.now() - timedelta(hours=1),
            estado=Solicitud.Estado.PENDIENTE,
        )
        cerradas = cerrar_solicitudes_vencidas()
        self.assertEqual(cerradas, 1)
        sol.refresh_from_db()
        self.assertEqual(sol.estado, Solicitud.Estado.VENCIDA)

    def test_benchmark_busqueda_rn11_100_maestros_1000_solicitudes(self):
        maestros_bulk = []
        for i in range(100):
            u = User.objects.create_user(
                username=f"m_bench_{i}",
                email=f"m_bench_{i}@test.cl",
                password="ClaveSegura!2026",
            )
            pm = PerfilMaestro.objects.create(
                usuario=u,
                rut=f"{20000000 + i}-1",
                especialidad="Gasfitería",
                tarifa_base=25000 + i * 10,
                estado_curaduria=PerfilMaestro.Estado.APROBADO,
                activo=True,
            )
            pm.comunas.add(self.concepcion)
            maestros_bulk.append(pm)

        solicitudes_bulk = [
            Solicitud(
                cliente=self.cliente_user,
                maestro=maestros_bulk[i % 100],
                servicio=self.srv_gasf,
                comuna=self.concepcion,
                descripcion=f"Trabajo {i}",
                direccion="Calle 1",
                precio_publicado=25000,
                estado=Solicitud.Estado.COMPLETADA,
            )
            for i in range(1000)
        ]
        Solicitud.objects.bulk_create(solicitudes_bulk)

        cli = Client()
        t0 = time.perf_counter()
        resp = cli.get(
            f"{reverse('masters')}?oficio=Gasfitería&comuna={self.concepcion.pk}"
        )
        duracion_ms = (time.perf_counter() - t0) * 1000
        self.assertEqual(resp.status_code, 200)
        self.assertLess(duracion_ms, 500.0)

    @override_settings(
        MAILTRAP_API_TOKEN="token-prueba-mailtrap",
        MAILTRAP_INBOX_ID="123456",
        MAILTRAP_USE_SANDBOX=True,
        MAILTRAP_API_URL="https://sandbox.api.mailtrap.io/api/send/123456",
    )
    def test_mailtrap_backend_configurado_en_settings_y_envio_api(self):
        self.assertTrue(hasattr(settings, "MAILTRAP_API_TOKEN"))
        self.assertTrue(hasattr(settings, "MAILTRAP_API_URL"))
        self.assertEqual(settings.EMAIL_HOST, "sandbox.smtp.mailtrap.io")

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.__enter__.return_value = mock_resp

        backend = MailtrapAPIEmailBackend()
        msg = EmailMultiAlternatives(
            subject="Prueba Mailtrap",
            body="Contenido plano",
            from_email="AlTiro Servicios <no-reply@altiro.cl>",
            to=["cliente@test.cl"],
        )
        msg.attach_alternative("<p>Contenido HTML</p>", "text/html")

        with patch("core.mail_backends.urllib.request.urlopen", return_value=mock_resp) as mocked:
            enviados = backend.send_messages([msg])

        self.assertEqual(enviados, 1)
        req = mocked.call_args[0][0]
        self.assertEqual(req.full_url, "https://sandbox.api.mailtrap.io/api/send/123456")
        self.assertEqual(req.get_header("Authorization"), "Bearer token-prueba-mailtrap")
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["subject"], "Prueba Mailtrap")
        self.assertEqual(body["to"][0]["email"], "cliente@test.cl")
        self.assertIn("<p>Contenido HTML</p>", body["html"])

    def test_sidebar_lateral_persistente_y_chat_burbujas(self):
        cli = Client()
        cli.force_login(self.cliente_user)
        for url in [
            reverse("dashboard"),
            reverse("cuenta_seguridad"),
            reverse("buzon_correos"),
            reverse("requests:mis_ordenes"),
        ]:
            resp = cli.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, "Buscar maestros")
            self.assertContains(resp, "Mis solicitudes")
            self.assertContains(resp, "Nueva solicitud")
            self.assertContains(resp, "Mis órdenes")

        mae = Client()
        mae.force_login(self.maestro_user)
        for url in [
            reverse("dashboard"),
            reverse("cuenta_seguridad"),
            reverse("buzon_correos"),
            reverse("requests:mis_ordenes"),
            reverse("maestro_servicios"),
        ]:
            resp = mae.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, "Mis servicios y comunas")
            self.assertContains(resp, "Disponibilidad")
            self.assertContains(resp, "Solicitudes recibidas")
            self.assertContains(resp, "Mensajes")
            self.assertContains(resp, "Órdenes")

        sol = Solicitud.objects.create(
            cliente=self.cliente_user,
            maestro=self.maestro_perfil,
            servicio=self.srv_gasf,
            comuna=self.concepcion,
            descripcion="Revisar llave de paso",
            direccion="Av. Los Carrera 100",
            precio_publicado=30000,
        )
        r_post = cli.post(
            reverse("requests:enviar_mensaje", args=[sol.pk]),
            {"contenido": "Mensaje del cliente"},
        )
        self.assertEqual(r_post.status_code, 302)
        self.assertIn("#chat-privado", r_post["Location"])

        r_ajax = mae.post(
            reverse("requests:enviar_mensaje", args=[sol.pk]),
            {"contenido": "Respuesta del maestro", "ajax": "1"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(r_ajax.status_code, 200)
        self.assertTrue(r_ajax.json().get("ok"))

        resp_chat = cli.get(reverse("requests:detalle_solicitud", args=[sol.pk]))
        self.assertContains(resp_chat, "chat-message--mine")
        self.assertContains(resp_chat, "chat-message--theirs")

        resp_wa_cli = cli.get(reverse("requests:chat_solicitud", args=[sol.pk]))
        self.assertEqual(resp_wa_cli.status_code, 200)
        self.assertContains(resp_wa_cli, "wa-msg--mine")
        self.assertContains(resp_wa_cli, "wa-msg--theirs")

        # RQ-16 en vista Mensajes: maestro no ve nombre real del cliente mientras está pendiente
        resp_wa_mae = mae.get(reverse("requests:chat_solicitud", args=[sol.pk]))
        self.assertEqual(resp_wa_mae.status_code, 200)
        self.assertNotContains(resp_wa_mae, "Camila Rojas")

        # Polling incremental JSON (?after_id) y resumen en tiempo real
        r_json_all = mae.get(reverse("requests:mensajes_json", args=[sol.pk]))
        self.assertEqual(r_json_all.status_code, 200)
        msgs_data = r_json_all.json()["mensajes"]
        self.assertEqual(len(msgs_data), 2)
        self.assertNotIn("Camila Rojas", msgs_data[0]["autor"])

        r_json_after = mae.get(
            f"{reverse('requests:mensajes_json', args=[sol.pk])}?after_id={msgs_data[0]['id']}"
        )
        self.assertEqual(len(r_json_after.json()["mensajes"]), 1)

        r_resumen = cli.get(reverse("requests:chat_resumen_json"))
        self.assertEqual(r_resumen.status_code, 200)
        self.assertTrue(r_resumen.json()["ok"])

    def test_buscar_maestros_se_muestra_dentro_del_panel(self):
        cli = Client()
        cli.force_login(self.cliente_user)
        resp = cli.get(reverse("dashboard_buscar_maestros"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Panel de trabajo")
        self.assertContains(resp, 'id="panel-filter-form"')
        self.assertContains(resp, "Buscar maestros verificados")
