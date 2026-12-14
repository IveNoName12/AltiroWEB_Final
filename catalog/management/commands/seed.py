from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import Usuario
from catalog.models import Comuna, Servicio
from masters.models import Licencia, MaestroServicio, PerfilMaestro
from requests.models import Evaluacion, Orden, Solicitud
from scheduling.models import BloqueDisponibilidad, DisponibilidadSemanal
from scheduling.services import generar_bloques_semanales


class Command(BaseCommand):
    help = "Carga datos sintéticos idempotentes para AlTiro (cumplimiento integral)."

    def demo_user(
        self,
        User,
        username,
        email,
        first_name,
        last_name,
        role,
        password,
        telefono="",
        comuna_obj=None,
    ):
        user, _ = User.objects.get_or_create(username=username)
        user.email = email
        user.first_name = first_name
        user.last_name = last_name
        user.is_active = True
        user.set_password(password)
        user.save(
            update_fields=["email", "first_name", "last_name", "is_active", "password"]
        )
        defaults = {
            "rol": role,
            "telefono": telefono,
            "comuna_oficial": comuna_obj,
            "comuna": comuna_obj.nombre if comuna_obj else "",
            "activo": True,
        }
        profile, created = Usuario.objects.get_or_create(user=user, defaults=defaults)
        if not created:
            profile.rol = role
            profile.telefono = telefono or profile.telefono
            if comuna_obj:
                profile.comuna_oficial = comuna_obj
                profile.comuna = comuna_obj.nombre
            profile.activo = True
            profile.save()
        return user

    def handle(self, *args, **options):
        User = get_user_model()
        comunas_data = [
            ("Concepción", "Biobío", "08101"),
            ("Talcahuano", "Biobío", "08110"),
            ("San Pedro de la Paz", "Biobío", "08108"),
            ("Chiguayante", "Biobío", "08103"),
            ("Hualpén", "Biobío", "08112"),
        ]
        comuna_objs = []
        for nombre, region, cut in comunas_data:
            obj, _ = Comuna.objects.get_or_create(
                nombre=nombre, defaults={"region": region, "codigo_cut": cut}
            )
            if not obj.codigo_cut:
                obj.codigo_cut = cut
                obj.save(update_fields=["codigo_cut"])
            comuna_objs.append(obj)

        concepcion = comuna_objs[0]

        servicios_data = [
            ("Electricidad domiciliaria", "Instalaciones, tableros y reparaciones eléctricas", 45000, True),
            ("Gas y calefont", "Instalación y mantención certificada de gas y calefont", 38000, True),
            ("Gasfitería", "Reparación de cañerías, llaves y filtraciones de agua", 30000, False),
            ("Pintura interior y exterior", "Pintura domiciliaria y terminaciones", 28000, False),
            ("Cerrajería", "Apertura y cambio de chapas domiciliarias", 25000, False),
        ]
        servicios_map = {}
        for nombre, desc, tarifa, req_sec in servicios_data:
            srv, _ = Servicio.objects.get_or_create(
                nombre=nombre,
                defaults={
                    "descripcion": desc,
                    "tarifa_referencial": tarifa,
                    "requiere_sec": req_sec,
                    "activo": True,
                },
            )
            if srv.requiere_sec != req_sec:
                srv.requiere_sec = req_sec
                srv.save(update_fields=["requiere_sec"])
            srv.comunas.add(*comuna_objs)
            servicios_map[nombre] = srv

        # Usuarios principales solicitados
        cliente_principal = self.demo_user(
            User,
            "correo@gmail.com",
            "correo@gmail.com",
            "Camila",
            "Cliente",
            Usuario.Rol.CLIENTE,
            "1234",
            telefono="911112222",
            comuna_obj=concepcion,
        )
        self.demo_user(
            User,
            "cliente.demo",
            "cliente@altiro.local",
            "Camila",
            "Rojas",
            Usuario.Rol.CLIENTE,
            "AlTiro-cliente-123!",
            telefono="922223333",
            comuna_obj=concepcion,
        )

        # Maestro principal (kurex.dexul@gmail.com / 1234)
        maestro_kurex_user = self.demo_user(
            User,
            "kurex.dexul@gmail.com",
            "kurex.dexul@gmail.com",
            "Carlos",
            "Maestro",
            Usuario.Rol.MAESTRO,
            "1234",
            telefono="933334444",
            comuna_obj=concepcion,
        )
        maestro_kurex, _ = PerfilMaestro.objects.get_or_create(
            usuario=maestro_kurex_user,
            defaults={
                "rut": "18456789-K",
                "especialidad": "Electricista SEC y Gasfitería",
                "descripcion": "Maestro verificado en el Gran Concepción.",
                "tarifa_base": 35000,
                "antecedentes_vence_el": timezone.localdate() + timedelta(days=180),
                "estado_curaduria": PerfilMaestro.Estado.APROBADO,
                "activo": True,
            },
        )
        if not maestro_kurex.rut:
            maestro_kurex.rut = "18456789-K"
            maestro_kurex.antecedentes_vence_el = timezone.localdate() + timedelta(days=180)
            maestro_kurex.save(update_fields=["rut", "antecedentes_vence_el"])
        maestro_kurex.comunas.add(*comuna_objs[:3])
        MaestroServicio.objects.get_or_create(
            maestro=maestro_kurex,
            servicio=servicios_map["Electricidad domiciliaria"],
            defaults={"precio": 42000, "modalidad": MaestroServicio.Modalidad.POR_TRABAJO},
        )
        MaestroServicio.objects.get_or_create(
            maestro=maestro_kurex,
            servicio=servicios_map["Gasfitería"],
            defaults={"precio": 30000, "modalidad": MaestroServicio.Modalidad.POR_TRABAJO},
        )
        Licencia.objects.get_or_create(
            maestro=maestro_kurex,
            tipo=Licencia.Tipo.SEC,
            numero="SEC-KUREX-001",
            defaults={
                "clase": "Clase A",
                "vence_el": timezone.localdate() + timedelta(days=20),
                "vigente": True,
            },
        )

        # Maestro demo SEC
        maestro_user = self.demo_user(
            User,
            "maestro.demo",
            "maestro@altiro.local",
            "Juan",
            "Pérez",
            Usuario.Rol.MAESTRO,
            "AlTiro-demo-123!",
            telefono="944445555",
            comuna_obj=concepcion,
        )
        maestro_demo, _ = PerfilMaestro.objects.get_or_create(
            usuario=maestro_user,
            defaults={
                "rut": "15234567-4",
                "especialidad": "Electricista SEC",
                "descripcion": "Maestro especialista certificado SEC.",
                "tarifa_base": 45000,
                "antecedentes_vence_el": timezone.localdate() + timedelta(days=365),
                "estado_curaduria": PerfilMaestro.Estado.APROBADO,
                "activo": True,
            },
        )
        if not maestro_demo.rut:
            maestro_demo.rut = "15234567-4"
            maestro_demo.save(update_fields=["rut"])
        maestro_demo.comunas.add(*comuna_objs)
        MaestroServicio.objects.get_or_create(
            maestro=maestro_demo,
            servicio=servicios_map["Electricidad domiciliaria"],
            defaults={"precio": 45000, "modalidad": MaestroServicio.Modalidad.POR_TRABAJO},
        )
        Licencia.objects.get_or_create(
            maestro=maestro_demo,
            tipo=Licencia.Tipo.SEC,
            numero="SEC-DEMO-001",
            defaults={
                "clase": "Clase B",
                "vence_el": timezone.localdate() + timedelta(days=365),
                "vigente": True,
            },
        )

        inicio = timezone.now().replace(minute=0, second=0, microsecond=0) + timedelta(days=1)
        BloqueDisponibilidad.objects.get_or_create(
            maestro=maestro_kurex, inicio=inicio, fin=inicio + timedelta(hours=2)
        )
        BloqueDisponibilidad.objects.get_or_create(
            maestro=maestro_demo, inicio=inicio, fin=inicio + timedelta(hours=2)
        )
        # Agenda semanal recurrente (sábados 10:00-12:00) y bloques de las próximas 4 semanas.
        for maestro_agenda in (maestro_kurex, maestro_demo):
            DisponibilidadSemanal.objects.get_or_create(
                maestro=maestro_agenda,
                dia_semana=DisponibilidadSemanal.Dia.SABADO,
                hora_inicio=time(10, 0),
                hora_fin=time(12, 0),
            )
            generar_bloques_semanales(maestro_agenda)

        # Curador / Moderador
        moderator = self.demo_user(
            User,
            "moderador.demo",
            "moderador@altiro.local",
            "Moderador",
            "Curador",
            Usuario.Rol.CURADOR,
            "AlTiro-moderador-123!",
            telefono="955556666",
            comuna_obj=concepcion,
        )
        moderator.is_staff = True
        moderator.save(update_fields=["is_staff"])

        # Admin Comercial
        comercial = self.demo_user(
            User,
            "comercial.demo",
            "comercial@altiro.local",
            "Admin",
            "Comercial",
            Usuario.Rol.ADMIN_COMERCIAL,
            "AlTiro-comercial-123!",
            telefono="966667777",
            comuna_obj=concepcion,
        )
        comercial.is_staff = True
        comercial.save(update_fields=["is_staff"])

        # Postulante pendiente (invisible en búsqueda pública)
        postulante_user = self.demo_user(
            User,
            "pedro.postulante@altiro.local",
            "pedro.postulante@altiro.local",
            "Pedro",
            "Postulante",
            Usuario.Rol.CLIENTE,
            "AlTiro-cliente-123!",
            telefono="977778888",
            comuna_obj=concepcion,
        )
        PerfilMaestro.objects.get_or_create(
            usuario=postulante_user,
            defaults={
                "rut": "19876543-0",
                "especialidad": "Pintura interior",
                "descripcion": "Postulante pendiente de revisión de curaduría.",
                "tarifa_base": 25000,
                "antecedentes_vence_el": timezone.localdate() + timedelta(days=120),
                "estado_curaduria": PerfilMaestro.Estado.PENDIENTE,
                "activo": False,
            },
        )

        # Solicitud histórica finalizada + evaluación para poblar métricas
        if not Solicitud.objects.filter(cliente=cliente_principal).exists():
            sol_done = Solicitud.objects.create(
                cliente=cliente_principal,
                maestro=maestro_kurex,
                servicio=servicios_map["Gasfitería"],
                comuna=concepcion,
                descripcion="Cambio de flexible y llave de paso en cocina.",
                direccion="Av. O'Higgins 1200, Concepción",
                precio_publicado=30000,
                modalidad_publicada="por_trabajo",
                estado=Solicitud.Estado.COMPLETADA,
            )
            orden_done = Orden.objects.create(
                solicitud=sol_done,
                cliente=cliente_principal,
                maestro=maestro_kurex,
                monto=30000,
                precio_final_propuesto=30000,
                precio_final_acordado=30000,
                estado=Orden.Estado.FINALIZADA,
            )
            Evaluacion.objects.create(
                orden=orden_done,
                cliente=cliente_principal,
                maestro=maestro_kurex,
                nota=5,
                comentario="Excelente trabajo, puntual y precio transparente.",
            )

        self.stdout.write(
            self.style.SUCCESS("Datos seed completos de AlTiro cargados correctamente.")
        )
