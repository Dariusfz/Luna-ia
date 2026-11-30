"""Utilidades para copiar horarios semanales entre sedes."""

from django.db import transaction

from .models import HorarioSede, Sede


def copiar_horarios(origen: Sede, destinos, reemplazar: bool = False) -> dict:
    """
    Copia los turnos de ``origen`` a una o varias sedes.

    - Si ``reemplazar`` es True, borra los turnos actuales de cada destino.
    - Si es False y el destino ya tiene turnos, se omite para no duplicar ni
      crear solapamientos.
    """
    turnos = list(origen.horarios.all())
    if not turnos:
        raise ValueError("La sede de origen no tiene horarios para copiar.")

    ids = []
    for sede in destinos:
        ids.append(sede.pk if isinstance(sede, Sede) else int(sede))
    destinos = list(
        Sede.objects.filter(pk__in=set(ids)).exclude(pk=origen.pk).order_by("nombre")
    )
    if not destinos:
        raise ValueError("Selecciona al menos una sede de destino diferente al origen.")

    copiados, omitidos, reemplazados = [], [], []
    with transaction.atomic():
        for destino in destinos:
            if reemplazar:
                destino.horarios.all().delete()
                reemplazados.append(destino.pk)
            elif destino.horarios.exists():
                omitidos.append(destino.pk)
                continue
            HorarioSede.objects.bulk_create(
                [
                    HorarioSede(
                        sede=destino,
                        dia_semana=turno.dia_semana,
                        hora_apertura=turno.hora_apertura,
                        hora_cierre=turno.hora_cierre,
                    )
                    for turno in turnos
                ]
            )
            copiados.append(destino.pk)

    return {
        "origen": origen.pk,
        "turnos": len(turnos),
        "copiados": copiados,
        "omitidos": omitidos,
        "reemplazados": reemplazados,
    }
