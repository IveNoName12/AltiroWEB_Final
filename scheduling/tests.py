from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from unittest.mock import patch

from accounts.models import Usuario
from audit.models import EventoAuditoria
from masters.models import PerfilMaestro
from scheduling.models import BloqueDisponibilidad, DisponibilidadSemanal
from scheduling.services import generar_bloques_semanales


class GenerarBloquesSemanalesTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="maestro-agenda-semanal",
            email="maestro-agenda-semanal@example.com",
            password="test-password",
        )
        Usuario.objects.create(user=user, rol=Usuario.Rol.MAESTRO)
        self.maestro = PerfilMaestro.objects.create(
            usuario=user,
            tarifa_base=45000,
        )

    def test_generacion_cubre_cuatro_semanas_y_es_idempotente(self):
        lunes = date(2026, 1, 5)
        DisponibilidadSemanal.objects.create(
            maestro=self.maestro,
            dia_semana=lunes.weekday(),
            hora_inicio=time(10),
            hora_fin=time(11),
        )
        zona = ZoneInfo("America/Santiago")
        ahora = datetime(2026, 1, 5, 8, tzinfo=zona)

        with timezone.override("America/Santiago"), patch(
            "scheduling.services.timezone.now",
            return_value=ahora,
        ):
            creados = generar_bloques_semanales(self.maestro, hoy=lunes)
            repetidos = generar_bloques_semanales(self.maestro, hoy=lunes)
            bloques = list(
                BloqueDisponibilidad.objects.filter(maestro=self.maestro)
            )
            horas_locales = [
                timezone.localtime(bloque.inicio).time()
                for bloque in bloques
            ]

        self.assertEqual(creados, 4)
        self.assertEqual(repetidos, 0)
        self.assertEqual(len(bloques), 4)
        self.assertEqual(horas_locales, [time(10)] * 4)

    def test_hora_local_se_conserva_antes_y_despues_de_ambos_cambios_dst(self):
        lunes = date(2026, 3, 30)
        DisponibilidadSemanal.objects.create(
            maestro=self.maestro,
            dia_semana=lunes.weekday(),
            hora_inicio=time(9),
            hora_fin=time(10),
        )
        zona = ZoneInfo("America/Santiago")

        with timezone.override("America/Santiago"), patch(
            "scheduling.services.timezone.now",
            return_value=datetime(2026, 3, 29, 8, tzinfo=zona),
        ):
            generar_bloques_semanales(self.maestro, hoy=date(2026, 3, 29))
            bloques_otoño = list(
                BloqueDisponibilidad.objects.filter(maestro=self.maestro)
            )
        horas_otoño = [
            timezone.localtime(bloque.inicio).hour
            for bloque in bloques_otoño
        ]
        offsets_otoño = [
            timezone.localtime(bloque.inicio).utcoffset()
            for bloque in bloques_otoño
        ]

        BloqueDisponibilidad.objects.filter(maestro=self.maestro).delete()
        with timezone.override("America/Santiago"), patch(
            "scheduling.services.timezone.now",
            return_value=datetime(2026, 8, 30, 8, tzinfo=zona),
        ):
            generar_bloques_semanales(self.maestro, hoy=date(2026, 8, 30))
            bloques_primavera = list(
                BloqueDisponibilidad.objects.filter(maestro=self.maestro)
            )
        horas_primavera = [
            timezone.localtime(bloque.inicio).hour
            for bloque in bloques_primavera
        ]
        offsets_primavera = [
            timezone.localtime(bloque.inicio).utcoffset()
            for bloque in bloques_primavera
        ]

        self.assertEqual(horas_otoño, [9] * 4)
        self.assertNotEqual(offsets_otoño[0], offsets_otoño[1])
        self.assertEqual(horas_primavera, [9] * 4)
        self.assertNotEqual(offsets_primavera[0], offsets_primavera[1])

    def test_no_genera_bloque_en_hora_local_inexistente_por_cambio_dst(self):
        domingo = date(2026, 9, 6)
        DisponibilidadSemanal.objects.create(
            maestro=self.maestro,
            dia_semana=domingo.weekday(),
            hora_inicio=time(0, 30),
            hora_fin=time(1, 30),
        )
        zona = ZoneInfo("America/Santiago")

        with timezone.override("America/Santiago"), patch(
            "scheduling.services.timezone.now",
            return_value=datetime(2026, 9, 5, 8, tzinfo=zona),
        ):
            creados = generar_bloques_semanales(
                self.maestro,
                hoy=date(2026, 9, 6),
            )

        self.assertEqual(creados, 3)
        self.assertEqual(
            list(
                BloqueDisponibilidad.objects.filter(
                    maestro=self.maestro
                ).values_list("inicio__date", flat=True)
            ),
            [date(2026, 9, 13), date(2026, 9, 20), date(2026, 9, 27)],
        )


class VistasDisponibilidadTests(TestCase):
    """Calendario de bloques y agenda semanal del maestro (requests:*)."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username="maestro-vistas",
            email="maestro-vistas@example.com",
            password="test-password",
        )
        Usuario.objects.create(user=self.user, rol=Usuario.Rol.MAESTRO)
        self.perfil = PerfilMaestro.objects.create(
            usuario=self.user,
            tarifa_base=45000,
        )
        self.client.force_login(self.user)
        self.dia = (timezone.localdate().weekday() + 1) % 7

    def datos_agenda(self):
        return {
            "dia_semana": str(self.dia),
            "hora_inicio": "10:00",
            "hora_fin": "11:00",
            "activa": "on",
        }

    def test_calendario_y_agenda_semanal_cargan_para_el_maestro(self):
        for nombre in ("requests:disponibilidad_maestro", "requests:agenda_semanal"):
            response = self.client.get(reverse(nombre))
            self.assertEqual(response.status_code, 200, nombre)
        self.assertContains(
            self.client.get(reverse("requests:disponibilidad_maestro")),
            "Disponibilidad",
        )

    def test_crear_y_eliminar_bloque_registra_auditoria(self):
        inicio = timezone.localtime(timezone.now() + timedelta(days=2))
        fin = inicio + timedelta(hours=2)
        url = reverse("requests:disponibilidad_maestro")
        response = self.client.post(
            url,
            {
                "inicio": inicio.strftime("%Y-%m-%dT%H:%M"),
                "fin": fin.strftime("%Y-%m-%dT%H:%M"),
            },
        )

        self.assertEqual(response.status_code, 302)
        bloque = self.perfil.bloques.get()
        self.assertTrue(
            EventoAuditoria.objects.filter(
                actor=self.user,
                accion="crear_bloque_disponibilidad",
                entidad_id=bloque.pk,
            ).exists()
        )

        self.client.post(url, {"accion": "eliminar_bloque", "bloque_id": bloque.pk})
        self.assertFalse(self.perfil.bloques.filter(pk=bloque.pk).exists())
        self.assertTrue(
            EventoAuditoria.objects.filter(
                actor=self.user,
                accion="eliminar_bloque_disponibilidad",
                entidad_id=bloque.pk,
            ).exists()
        )

    def test_no_permite_bloque_solapado(self):
        inicio = timezone.localtime(timezone.now() + timedelta(days=2))
        BloqueDisponibilidad.objects.create(
            maestro=self.perfil,
            inicio=inicio,
            fin=inicio + timedelta(hours=2),
        )
        desde = inicio + timedelta(hours=1)
        response = self.client.post(
            reverse("requests:disponibilidad_maestro"),
            {
                "inicio": desde.strftime("%Y-%m-%dT%H:%M"),
                "fin": (desde + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.perfil.bloques.count(), 1)
        self.assertContains(response, "se solapa con otro existente")

    def test_no_permite_bloque_en_el_pasado(self):
        pasado = timezone.localtime(timezone.now() - timedelta(days=1))
        response = self.client.post(
            reverse("requests:disponibilidad_maestro"),
            {
                "inicio": pasado.strftime("%Y-%m-%dT%H:%M"),
                "fin": (pasado + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.perfil.bloques.count(), 0)

    def test_bloque_reservado_no_se_puede_eliminar(self):
        inicio = timezone.now() + timedelta(days=2)
        bloque = BloqueDisponibilidad.objects.create(
            maestro=self.perfil,
            inicio=inicio,
            fin=inicio + timedelta(hours=1),
            reservado=True,
        )
        self.client.post(
            reverse("requests:disponibilidad_maestro"),
            {"accion": "eliminar_bloque", "bloque_id": bloque.pk},
        )

        self.assertTrue(self.perfil.bloques.filter(pk=bloque.pk).exists())

    def test_maestro_no_elimina_bloque_de_otro(self):
        otro = get_user_model().objects.create_user(
            username="otro-maestro-bloque",
            email="otro-maestro-bloque@example.com",
            password="test-password",
        )
        Usuario.objects.create(user=otro, rol=Usuario.Rol.MAESTRO)
        perfil_ajeno = PerfilMaestro.objects.create(usuario=otro, tarifa_base=45000)
        inicio = timezone.now() + timedelta(days=2)
        bloque_ajeno = BloqueDisponibilidad.objects.create(
            maestro=perfil_ajeno,
            inicio=inicio,
            fin=inicio + timedelta(hours=1),
        )
        self.client.raise_request_exception = False
        response = self.client.post(
            reverse("requests:disponibilidad_maestro"),
            {"accion": "eliminar_bloque", "bloque_id": bloque_ajeno.pk},
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            BloqueDisponibilidad.objects.filter(pk=bloque_ajeno.pk).exists()
        )

    def test_guardar_agenda_genera_bloques_y_repetir_no_duplica(self):
        url = reverse("requests:agenda_semanal")
        response = self.client.post(url, self.datos_agenda())

        self.assertRedirects(response, url)
        agenda = self.perfil.disponibilidades_semanales.get()
        cantidad_inicial = self.perfil.bloques.count()
        self.assertGreaterEqual(cantidad_inicial, 3)

        datos = self.datos_agenda()
        datos["agenda_id"] = str(agenda.pk)
        response = self.client.post(url, datos)

        self.assertRedirects(response, url)
        self.assertEqual(self.perfil.disponibilidades_semanales.count(), 1)
        self.assertEqual(self.perfil.bloques.count(), cantidad_inicial)

    def test_alternar_agenda_desactiva_sin_borrar_bloques_generados(self):
        url = reverse("requests:agenda_semanal")
        self.client.post(url, self.datos_agenda())
        agenda = self.perfil.disponibilidades_semanales.get()
        cantidad = self.perfil.bloques.count()

        self.client.post(url, {"accion": "alternar_agenda", "item_id": agenda.pk})

        agenda.refresh_from_db()
        self.assertFalse(agenda.activa)
        self.assertEqual(self.perfil.bloques.count(), cantidad)

    def test_maestro_no_puede_editar_agenda_de_otro(self):
        otro = get_user_model().objects.create_user(
            username="otro-maestro-agenda",
            email="otro-maestro-agenda@example.com",
            password="test-password",
        )
        Usuario.objects.create(user=otro, rol=Usuario.Rol.MAESTRO)
        perfil_ajeno = PerfilMaestro.objects.create(usuario=otro, tarifa_base=45000)
        agenda_ajena = DisponibilidadSemanal.objects.create(
            maestro=perfil_ajeno,
            dia_semana=self.dia,
            hora_inicio="10:00",
            hora_fin="11:00",
        )
        self.client.raise_request_exception = False
        datos = self.datos_agenda()
        datos["agenda_id"] = str(agenda_ajena.pk)

        response = self.client.post(reverse("requests:agenda_semanal"), datos)

        self.assertEqual(response.status_code, 404)

    def test_usuario_sin_perfil_de_maestro_recibe_403(self):
        cliente = get_user_model().objects.create_user(
            username="cliente-sin-agenda",
            email="cliente-sin-agenda@example.com",
            password="test-password",
        )
        Usuario.objects.create(user=cliente, rol=Usuario.Rol.CLIENTE)
        self.client.force_login(cliente)
        self.client.raise_request_exception = False

        for nombre in ("requests:disponibilidad_maestro", "requests:agenda_semanal"):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 403, nombre)
