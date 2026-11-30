"""Cálculo de acceso, módulos y límites de uso del plan (sedes y usuarios)."""

from django.db.models import Q
from django.utils import timezone

from .modulos import MODULOS_TODOS, detalle_modulos
from .services import obtener_suscripcion


def _limite(valor: int) -> int:
    """0 = sin límite."""
    return int(valor or 0)


def uso_sedes(organizacion) -> int:
    return organizacion.sedes.filter(activa=True).count()


def uso_usuarios(organizacion) -> int:
    from users.models import Invitacion, Usuario

    usuarios = (
        Usuario.objects.filter(
            is_active=True, is_superuser=False, sedes__organizacion=organizacion
        )
        .distinct()
        .count()
    )
    pendientes = (
        Invitacion.objects.filter(
            cancelada=False,
            aceptada_en__isnull=True,
            expira__gt=timezone.now(),
        )
        .filter(Q(sedes__organizacion=organizacion) | Q(sedes__isnull=True))
        .distinct()
        .count()
    )
    return usuarios + pendientes


def resumen_acceso(organizacion, usuario=None) -> dict:
    suscripcion = obtener_suscripcion(organizacion)
    es_superusuario = bool(usuario and usuario.is_superuser)

    if es_superusuario:
        modulos = list(MODULOS_TODOS)
        limite_sedes = 0
        limite_usuarios = 0
    else:
        modulos = suscripcion.modulos_habilitados
        limite_sedes = _limite(suscripcion.limite_sedes)
        limite_usuarios = _limite(suscripcion.limite_usuarios)

    sedes = uso_sedes(organizacion)
    usuarios = uso_usuarios(organizacion)
    puede_agregar_sede = not limite_sedes or sedes < limite_sedes
    puede_agregar_usuario = not limite_usuarios or usuarios < limite_usuarios

    return {
        "estado": suscripcion.estado,
        "estado_efectivo": suscripcion.estado_efectivo,
        "acceso_permitido": suscripcion.acceso_permitido,
        "plan": (
            {"id": suscripcion.plan_id, "nombre": suscripcion.plan.nombre}
            if suscripcion.plan
            else None
        ),
        "modulos": modulos,
        "modulos_detalle": detalle_modulos(modulos),
        "limites": {
            "sedes": limite_sedes,
            "usuarios": limite_usuarios,
            "tokens": (
                suscripcion.plan.limite_tokens_llm if suscripcion.plan else 0
            ),
        },
        "uso": {"sedes": sedes, "usuarios": usuarios},
        "puede_agregar_sede": es_superusuario or puede_agregar_sede,
        "puede_agregar_usuario": es_superusuario or puede_agregar_usuario,
    }


def validar_limite_sede(organizacion, usuario=None) -> str | None:
    if usuario and usuario.is_superuser:
        return None
    suscripcion = obtener_suscripcion(organizacion)
    limite = _limite(suscripcion.limite_sedes)
    if not limite:
        return None
    usadas = uso_sedes(organizacion)
    if usadas < limite:
        return None
    return (
        f"Tu plan {suscripcion.plan.nombre if suscripcion.plan else ''} permite "
        f"{limite} sede(s) activa(s) y ya tienes {usadas}. Desactiva una sede o "
        "cambia de plan para agregar otra."
    )


def validar_limite_usuario(organizacion, usuario=None) -> str | None:
    if usuario and usuario.is_superuser:
        return None
    suscripcion = obtener_suscripcion(organizacion)
    limite = _limite(suscripcion.limite_usuarios)
    if not limite:
        return None
    usados = uso_usuarios(organizacion)
    if usados < limite:
        return None
    return (
        f"Tu plan {suscripcion.plan.nombre if suscripcion.plan else ''} permite "
        f"{limite} usuario(s) y ya tienes {usados} entre personal e invitaciones "
        "pendientes. Desactiva un usuario o cambia de plan."
    )
