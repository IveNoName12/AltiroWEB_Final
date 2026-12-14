from datetime import datetime, timezone as datetime_timezone, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from scheduling.models import BloqueDisponibilidad, DisponibilidadSemanal

ZONA_CHILE = ZoneInfo("America/Santiago")


def _hora_local(fecha, hora, zona):
    sin_zona = datetime.combine(fecha, hora)
    con_zona = timezone.make_aware(sin_zona, zona)
    vuelta = con_zona.astimezone(datetime_timezone.utc).astimezone(zona)
    if vuelta.replace(tzinfo=None) != sin_zona:
        return None
    return con_zona


def generar_bloques_semanales(maestro=None, hoy=None):
    ahora = timezone.now()
    fecha_inicio = hoy or timezone.localtime(ahora, ZONA_CHILE).date()
    agendas = DisponibilidadSemanal.objects.filter(activa=True).select_related(
        "maestro"
    )
    if maestro is not None:
        agendas = agendas.filter(maestro=maestro)

    creados = 0
    for agenda in agendas:
        for desplazamiento in range(28):
            fecha = fecha_inicio + timedelta(days=desplazamiento)
            if fecha.weekday() != agenda.dia_semana:
                continue
            inicio = _hora_local(fecha, agenda.hora_inicio, ZONA_CHILE)
            fin = _hora_local(fecha, agenda.hora_fin, ZONA_CHILE)
            if inicio is None or fin is None or inicio <= ahora:
                continue
            _, creado = BloqueDisponibilidad.objects.get_or_create(
                maestro=agenda.maestro,
                inicio=inicio,
                fin=fin,
                defaults={"reservado": False},
            )
            creados += int(creado)
    return creados
