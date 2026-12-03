"""Cálculo de acceso, módulos y límites de uso del plan (sedes y usuarios)."""

from django.db.models import Q, Sum
from django.utils import timezone

from .modulos import MODULOS_TODOS, detalle_modulos
from .services import obtener_suscripcion


def _limite(valor: int) -> int:
    """0 = sin límite."""
    return int(valor or 0)


def uso_sedes(organizacion) -> int:
    return organizacion.sedes.filter(activa=True).count()


def uso_almacenamiento(organizacion) -> int:
    """Bytes ocupados por los documentos clínicos de la organización."""
    from documentos.models import Documento

    total = Documento.objects.filter(sede__organizacion=organizacion).aggregate(
        total=Sum("tamano_bytes")
    )["total"]
    return int(total or 0)


def limite_almacenamiento_bytes(suscripcion) -> int:
    """Límite del plan en bytes. 0 = sin límite."""
    if suscripcion is None or suscripcion.plan is None:
        return 0
    gb = _limite(suscripcion.plan.limite_almacenamiento_gb)
    return gb * 1024**3 if gb else 0


def validar_almacenamiento(organizacion, bytes_nuevos, usuario=None) -> str | None:
    """
    Devuelve un mensaje si el archivo nuevo supera el espacio del plan.
    Los superusuarios no tienen límite.
    """
    if usuario is not None and usuario.is_superuser:
        return None
    suscripcion = obtener_suscripcion(organizacion)
    limite = limite_almacenamiento_bytes(suscripcion)
    if not limite:
        return None
    usado = uso_almacenamiento(organizacion)
    if usado + max(0, int(bytes_nuevos or 0)) <= limite:
        return None
    disponible = max(limite - usado, 0)
    plan = suscripcion.plan.nombre if suscripcion.plan else "actual"
    return (
        f"El plan {plan} incluye "
        f"{suscripcion.plan.limite_almacenamiento_gb} GB de almacenamiento y "
        f"solo quedan {disponible / 1024**3:.2f} GB. Elimina documentos o "
        "cambia de plan para subir archivos nuevos."
    )


def uso_usuarios(organizacion) -> int:
    from sedes.models import Organizacion
    from users.models import Invitacion, Usuario

    # En una instalación de una sola organización, los usuarios sin sede
    # asignada igual caen en esa organización (organizacion_de usa la primera),
    # así que deben contar para el límite. Con varias organizaciones, solo
    # cuentan los que tienen al menos una sede de la organización.
    primera = Organizacion.objects.order_by("pk").first()
    es_principal = bool(primera and primera.pk == organizacion.pk)

    usuarios_qs = Usuario.objects.filter(
        is_active=True, is_superuser=False
    )
    if es_principal:
        usuarios_qs = usuarios_qs.filter(
            Q(sedes__organizacion=organizacion) | Q(sedes__isnull=True)
        )
    else:
        usuarios_qs = usuarios_qs.filter(sedes__organizacion=organizacion)
    usuarios = usuarios_qs.distinct().count()

    invitaciones_qs = Invitacion.objects.filter(
        cancelada=False,
        aceptada_en__isnull=True,
        expira__gt=timezone.now(),
    )
    filtro_invitaciones = Q(sedes__organizacion=organizacion)
    if es_principal:
        filtro_invitaciones |= Q(sedes__isnull=True)
    pendientes = (
        invitaciones_qs.filter(filtro_invitaciones).distinct().count()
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

    limite_almacenamiento_gb = (
        0
        if es_superusuario
        else (
            _limite(suscripcion.plan.limite_almacenamiento_gb)
            if suscripcion.plan
            else 0
        )
    )
    limite_almacenamiento = limite_almacenamiento_gb * 1024**3
    almacenamiento_usado = uso_almacenamiento(organizacion)
    almacenamiento_disponible = (
        max(limite_almacenamiento - almacenamiento_usado, 0)
        if limite_almacenamiento
        else 0
    )
    porcentaje_almacenamiento = (
        round(almacenamiento_usado * 100 / limite_almacenamiento, 1)
        if limite_almacenamiento
        else 0.0
    )
    puede_subir_documento = (
        es_superusuario
        or not limite_almacenamiento
        or almacenamiento_usado < limite_almacenamiento
    )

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
            "almacenamiento_gb": limite_almacenamiento_gb,
        },
        "uso": {
            "sedes": sedes,
            "usuarios": usuarios,
            "almacenamiento_bytes": almacenamiento_usado,
        },
        "almacenamiento": {
            "limite_gb": limite_almacenamiento_gb,
            "limite_bytes": limite_almacenamiento,
            "usado_bytes": almacenamiento_usado,
            "disponible_bytes": almacenamiento_disponible,
            "porcentaje": porcentaje_almacenamiento,
            "puede_subir": puede_subir_documento,
        },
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


def validar_activar_sede(organizacion, sede, usuario=None) -> str | None:
    if usuario and usuario.is_superuser:
        return None
    if sede.activa:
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
        f"{limite} sede(s) activa(s) y ya tienes {usadas}. Desactiva otra sede "
        "o cambia de plan para activar esta."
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
