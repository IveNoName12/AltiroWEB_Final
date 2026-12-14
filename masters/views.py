from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Avg, Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import Usuario
from audit.models import EventoAuditoria
from catalog.models import Comuna, Servicio
from masters.models import Licencia, MaestroServicio, PerfilMaestro
from masters.utils import texto_requiere_sec, validar_archivo_seguro
from requests.models import Evaluacion


@login_required
def maestro_servicios(request):
    perfil = getattr(request.user, "perfil_maestro", None)
    if not perfil:
        raise PermissionDenied("Debes postular primero como maestro para gestionar servicios.")

    servicios_catalogo = Servicio.objects.filter(activo=True).order_by("nombre")
    comunas_catalogo = Comuna.objects.filter(activa=True).order_by("nombre")

    if request.method == "POST":
        accion = request.POST.get("accion", "agregar_servicio")

        if accion == "agregar_servicio":
            servicio_id = request.POST.get("servicio_id")
            precio_raw = request.POST.get("precio") or "0"
            modalidad = request.POST.get("modalidad") or MaestroServicio.Modalidad.POR_TRABAJO
            servicio = get_object_or_404(Servicio, pk=servicio_id, activo=True)

            try:
                precio = int(precio_raw)
                if precio <= 0:
                    raise ValueError()
            except ValueError:
                messages.error(request, "El precio debe ser mayor a $0.")
                return redirect("maestro_servicios")

            if modalidad not in MaestroServicio.Modalidad.values:
                modalidad = MaestroServicio.Modalidad.POR_TRABAJO

            if (servicio.requiere_sec or texto_requiere_sec(servicio.nombre)) and not perfil.tiene_sec_vigente():
                messages.error(
                    request,
                    f"El servicio '{servicio.nombre}' exige una licencia SEC vigente antes de publicarse.",
                )
                return redirect("maestro_servicios")

            MaestroServicio.objects.update_or_create(
                maestro=perfil,
                servicio=servicio,
                defaults={"precio": precio, "modalidad": modalidad, "activo": True},
            )
            EventoAuditoria.objects.create(
                actor=request.user,
                accion="maestro_actualizar_servicio",
                entidad="MaestroServicio",
                entidad_id=perfil.pk,
                datos={"servicio": servicio.nombre, "precio": precio, "modalidad": modalidad},
            )
            messages.success(request, f"Servicio '{servicio.nombre}' guardado correctamente.")

        elif accion == "desactivar_servicio":
            ms_id = request.POST.get("maestro_servicio_id")
            ms = get_object_or_404(MaestroServicio, pk=ms_id, maestro=perfil)
            ms.activo = not ms.activo
            ms.save(update_fields=["activo"])
            messages.info(
                request,
                f"Servicio '{ms.servicio.nombre}' {'activado' if ms.activo else 'ocultado'}.",
            )

        elif accion == "actualizar_comunas":
            comunas_ids = request.POST.getlist("comunas")
            comunas_sel = Comuna.objects.filter(pk__in=comunas_ids, activa=True)
            if not comunas_sel.exists():
                messages.error(request, "Debes mantener al menos una comuna de cobertura.")
            else:
                perfil.comunas.set(comunas_sel)
                messages.success(request, "Comunas de cobertura actualizadas.")

        elif accion == "renovar_sec":
            clase = (request.POST.get("sec_clase") or "").strip()
            numero = (request.POST.get("sec_numero") or "").strip()
            vence_raw = request.POST.get("sec_vence_el") or ""
            archivo = request.FILES.get("archivo_sec")
            try:
                vence_el = date.fromisoformat(vence_raw)
            except ValueError:
                messages.error(request, "Fecha de vencimiento SEC inválida.")
                return redirect("maestro_servicios")

            if not numero or vence_el < timezone.localdate():
                messages.error(
                    request, "Ingresa un número SEC válido y una fecha de vigencia futura."
                )
                return redirect("maestro_servicios")

            if archivo:
                try:
                    validar_archivo_seguro(archivo, permitir_pdf=True)
                except ValidationError as exc:
                    for err in exc.messages:
                        messages.error(request, err)
                    return redirect("maestro_servicios")

            defaults = {
                "clase": clase,
                "vence_el": vence_el,
                "vigente": True,
                "aviso_30_enviado": False,
            }
            if archivo:
                defaults["archivo"] = archivo
            Licencia.objects.update_or_create(
                maestro=perfil, tipo=Licencia.Tipo.SEC, numero=numero, defaults=defaults
            )
            messages.success(request, "Licencia SEC registrada/renovada correctamente.")

        return redirect("maestro_servicios")

    ofrecidos = perfil.servicios_ofrecidos.select_related("servicio").order_by(
        "servicio__nombre"
    )
    comunas_asignadas = set(perfil.comunas.values_list("id", flat=True))
    return render(
        request,
        "masters/mis_servicios.html",
        {
            "rol": Usuario.Rol.MAESTRO,
            "usuario": request.user,
            "perfil": perfil,
            "servicios_catalogo": servicios_catalogo,
            "comunas_catalogo": comunas_catalogo,
            "comunas_asignadas": comunas_asignadas,
            "ofrecidos": ofrecidos,
            "licencias": perfil.licencias.all(),
        },
    )


def ficha_maestro(request, maestro_id):
    perfil = get_object_or_404(
        PerfilMaestro.objects.select_related("usuario").prefetch_related(
            "comunas", "licencias", "bloques"
        ),
        pk=maestro_id,
    )
    if (
        not perfil.activo
        or perfil.estado_curaduria != PerfilMaestro.Estado.APROBADO
        or not perfil.tiene_antecedentes_vigentes()
    ):
        raise Http404("Maestro no disponible públicamente.")

    servicios_visibles = perfil.servicios_visibles()
    bloques_disponibles = perfil.bloques.filter(
        reservado=False, inicio__gte=timezone.now()
    ).order_by("inicio")
    evaluaciones = Evaluacion.objects.filter(maestro=perfil).select_related("cliente")[
        :10
    ]
    resumen_eval = Evaluacion.objects.filter(maestro=perfil).aggregate(
        promedio=Avg("nota"), total=Count("id")
    )
    sec_vigente = perfil.sec_vigente()

    # RN-06: nunca exponer RUT completo, dirección particular, carné ni antecedentes en la ficha pública
    return render(
        request,
        "masters/ficha.html",
        {
            "maestro": perfil,
            "servicios_visibles": servicios_visibles,
            "bloques_disponibles": bloques_disponibles,
            "evaluaciones": evaluaciones,
            "promedio_nota": round(resumen_eval["promedio"] or 0, 1),
            "total_eval": resumen_eval["total"],
            "sec_vigente": sec_vigente,
        },
    )
