"""
Medición y límite del consumo de tokens del LLM por organización.

Cada llamada al proveedor registra sus tokens (entrada/salida) y un costo
estimado. Antes de llamar al LLM se comprueba el límite del **periodo de
suscripción** (no el mes calendario) y el bloqueo manual. El objetivo es que una
clínica no pueda consumir más de lo contratado ni agotar la cuota compartida de
la API. El consumo solo vuelve a cero cuando se renueva o se paga de nuevo la
suscripción.
"""

import json
import logging
from datetime import datetime, time
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from .models import ConsumoLLM

logger = logging.getLogger(__name__)


class LimiteConsumoLLM(Exception):
    """La organización alcanzó su límite mensual o está bloqueada."""


def _organizacion(organizacion=None):
    if organizacion is not None:
        return organizacion
    try:
        from sedes.models import Organizacion

        return Organizacion.objects.first()
    except Exception:
        # En pruebas sin base de datos o si la tabla aún no existe.
        logger.debug("No se pudo resolver la organización para el consumo LLM")
        return None


def inicio_del_mes():
    local = timezone.localtime()
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _inicio_local(fecha):
    """Medianoche local de una fecha (date) como datetime consciente de zona."""
    return timezone.make_aware(
        datetime.combine(fecha, time.min), timezone.get_current_timezone()
    )


def periodo_consumo(organizacion=None):
    """
    Periodo de consumo de tokens: (inicio, fin).

    Se ancla al **periodo pagado de la suscripción** (`periodo_inicio`), no al mes
    calendario. Así el consumo no se reinicia el día 1: sigue contando hasta que
    se renueve o cambie la suscripción. En prueba se usa la fecha de creación de
    la suscripción. Sin suscripción/periodo se usa el mes calendario como respaldo.

    Devuelve `(datetime` de inicio, `date` de fin o `None`).
    """
    organizacion = _organizacion(organizacion)
    if organizacion is not None:
        # Consulta directa: evita usar una relación inversa cacheada y obsoleta.
        from suscripciones.models import Suscripcion

        suscripcion = (
            Suscripcion.objects.filter(organizacion=organizacion)
            .only("periodo_inicio", "periodo_fin", "estado", "creada")
            .first()
        )
        if suscripcion is not None:
            desde = suscripcion.periodo_inicio
            if desde is None and suscripcion.estado == suscripcion.Estado.PRUEBA:
                desde = suscripcion.creada.date()
            if desde is not None:
                inicio = _inicio_local(desde)
                if inicio <= timezone.localtime():
                    return inicio, suscripcion.periodo_fin
    return inicio_del_mes(), None


def tokens_usados_periodo(organizacion=None) -> int:
    """Tokens consumidos dentro del periodo de suscripción vigente."""
    organizacion = _organizacion(organizacion)
    if organizacion is None:
        return 0
    inicio, _ = periodo_consumo(organizacion)
    total = ConsumoLLM.objects.filter(
        organizacion=organizacion, creado__gte=inicio
    ).aggregate(total=Sum("tokens_total"))["total"]
    return int(total or 0)


def meses_del_periodo(organizacion=None) -> int:
    """
    Meses que cubre el periodo pagado (1 para mensual, 12 para anual).

    Sirve para escalar el límite del plan, que está expresado por mes, cuando el
    cliente paga un periodo mayor. Sin fechas se asume 1 mes.
    """
    organizacion = _organizacion(organizacion)
    if organizacion is None:
        return 1
    from suscripciones.models import Suscripcion

    suscripcion = (
        Suscripcion.objects.filter(organizacion=organizacion)
        .only("periodo_inicio", "periodo_fin")
        .first()
    )
    if suscripcion and suscripcion.periodo_inicio and suscripcion.periodo_fin:
        dias = (suscripcion.periodo_fin - suscripcion.periodo_inicio).days
        if dias > 0:
            return max(1, round(dias / 30))
    return 1


def limite_tokens_periodo(organizacion=None) -> int:
    """Límite de tokens del periodo: límite mensual × meses del periodo pagado."""
    organizacion = _organizacion(organizacion)
    if organizacion is None:
        return 0
    base = int(organizacion.limite_tokens_llm_mensual or 0)
    if not base:
        return 0
    return base * meses_del_periodo(organizacion)


# Nombre anterior: se mantiene para comandos y pruebas existentes.
tokens_usados_mes = tokens_usados_periodo


def verificar_limite(organizacion=None) -> None:
    """
    Lanza LimiteConsumoLLM si la organización no puede hacer más llamadas.
    Nunca debe tumbar el flujo por un error de medición: se registra y se sigue.
    """
    try:
        organizacion = _organizacion(organizacion)
        if organizacion is None:
            return
        if organizacion.consumo_llm_bloqueado:
            raise LimiteConsumoLLM(
                "El servicio de IA está temporalmente bloqueado por la clínica. "
                "Contacta al administrador."
            )
        limite = limite_tokens_periodo(organizacion)
        if limite and tokens_usados_periodo(organizacion) >= limite:
            raise LimiteConsumoLLM(
                "La clínica alcanzó su límite de tokens de IA del periodo "
                "contratado. Contacta al administrador para ampliar el plan."
            )
    except LimiteConsumoLLM:
        raise
    except Exception:
        logger.debug("No se pudo verificar el límite de consumo LLM", exc_info=True)


def _estimar_tokens(texto) -> int:
    if not texto:
        return 0
    if not isinstance(texto, str):
        texto = json.dumps(texto, ensure_ascii=False, default=str)
    return max(1, len(texto) // 4)


def _entero(valor) -> int:
    try:
        return max(0, int(valor or 0))
    except (TypeError, ValueError):
        return 0


def _costo(tokens_entrada: int, tokens_salida: int) -> Decimal:
    precio_entrada = Decimal(
        str(getattr(settings, "LLM_COSTO_ENTRADA_POR_MILLON", 0) or 0)
    )
    precio_salida = Decimal(
        str(getattr(settings, "LLM_COSTO_SALIDA_POR_MILLON", 0) or 0)
    )
    return (
        Decimal(tokens_entrada) * precio_entrada
        + Decimal(tokens_salida) * precio_salida
    ) / Decimal(1_000_000)


def registrar_uso(
    usage,
    mensajes,
    respuesta,
    *,
    modelo: str = "",
    origen: str = ConsumoLLM.Origen.OTRO,
    organizacion=None,
    referencia: str = "",
) -> None:
    """Guarda el consumo de una llamada. Nunca rompe la respuesta al usuario."""
    try:
        usage = usage if isinstance(usage, dict) else {}
        entrada = _entero(usage.get("prompt_tokens") or usage.get("input_tokens"))
        salida = _entero(usage.get("completion_tokens") or usage.get("output_tokens"))
        if not entrada:
            entrada = _estimar_tokens(mensajes)
        if not salida:
            contenido = (
                respuesta.get("content") if isinstance(respuesta, dict) else respuesta
            )
            salida = _estimar_tokens(contenido)
        total = _entero(usage.get("total_tokens")) or entrada + salida
        ConsumoLLM.objects.create(
            organizacion=_organizacion(organizacion),
            origen=origen,
            modelo=modelo or getattr(settings, "LLM_MODEL", ""),
            tokens_entrada=entrada,
            tokens_salida=salida,
            tokens_total=total,
            costo_estimado=_costo(entrada, salida),
            referencia=referencia[:120],
        )
    except Exception:
        logger.debug("No se pudo registrar el consumo LLM", exc_info=True)
