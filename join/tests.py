import io
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import Usuario
from catalog.models import Comuna, Servicio
from masters.models import PerfilMaestro


def _crear_png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), color=(23, 105, 224)).save(buf, format="PNG")
    return buf.getvalue()


class JoinWizardTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="postulante@altiro.local",
            email="postulante@altiro.local",
            password="Password123!",
            first_name="Camila",
            last_name="Cliente",
        )
        Usuario.objects.create(
            user=self.user,
            rol=Usuario.Rol.CLIENTE,
            telefono="911112222",
        )
        self.comuna = Comuna.objects.create(nombre="Concepción", activa=True)
        self.servicio = Servicio.objects.create(
            nombre="Gasfitería",
            tarifa_referencial=30000,
            requiere_sec=False,
            activo=True,
        )

    def test_join_renderiza_wizard_y_resumen_sin_estilos_rotos(self):
        self.client.login(username="postulante@altiro.local", password="Password123!")
        resp = self.client.get(reverse("join"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="postulacion-wizard"')
        self.assertContains(resp, 'class="wizard-stepper"')
        self.assertContains(resp, 'name="tipo_documento"')
        self.assertContains(resp, 'maxlength="9"')
        self.assertContains(resp, 'maxlength="12"')
        self.assertContains(resp, 'class="checkbox-card')
        self.assertContains(resp, 'data-upload-zone')
        self.assertContains(resp, 'id="live-checklist"')

    def test_postulacion_con_pasaporte_valido_se_guarda(self):
        self.client.login(username="postulante@altiro.local", password="Password123!")
        png_bytes = _crear_png_bytes()
        resp = self.client.post(
            reverse("join"),
            data={
                "nombre": "Carlos",
                "apellido": "Mendoza",
                "tipo_documento": "pasaporte",
                "rut": "AB123456",
                "telefono": "912345678",
                "correo": "carlos@altiro.local",
                "direccion": "Av. Ohiggins 450",
                "especialidad": "Gasfiteria",
                "tarifa_base": "25000",
                "servicios": [str(self.servicio.pk)],
                "comunas": [str(self.comuna.pk)],
                "antecedentes_vence_el": (timezone.localdate() + timedelta(days=90)).isoformat(),
                "foto_carne": SimpleUploadedFile("carne.png", png_bytes, content_type="image/png"),
                "certificado_antecedentes": SimpleUploadedFile("ant.png", png_bytes, content_type="image/png"),
            },
        )
        self.assertEqual(resp.status_code, 302)
        perfil = PerfilMaestro.objects.get(usuario=self.user)
        self.assertEqual(perfil.rut, "P:AB123456")

    def test_errores_multiples_se_muestran_todos_juntos_en_rojo(self):
        self.client.login(username="postulante@altiro.local", password="Password123!")
        resp = self.client.post(
            reverse("join"),
            data={
                "nombre": "",
                "apellido": "",
                "tipo_documento": "pasaporte",
                "rut": "ABC",
                "telefono": "123",
                "correo": "mal",
                "direccion": "sin numero",
                "especialidad": "",
                "tarifa_base": "100",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="server-error-summary"')
        self.assertContains(resp, "is-field-invalid")
        self.assertContains(resp, "Paso 1 · Nombre:")
        self.assertContains(resp, "Paso 2 · Servicios:")
        self.assertContains(resp, "Paso 3 · Foto de documento / carné:")
