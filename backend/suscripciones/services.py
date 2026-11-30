import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from sedes.models import Organizacion

from .models import EventoPasarela, FacturaSuscripcion, Plan, Suscripcion
from .pasarelas.base import PasarelaError, WebhookInvalido
from .pasarelas.fabrica import obtener_pasarela

ESTADOS_EXTERNOS = {
    "active": Suscripcion.Estado.ACTIVA,
    "trialing": Suscripcion.Estado.PRUEBA,
    "past_due": Suscripcion.Estado.MOROSA,
    "paused": Suscripcion.Estado.VENCIDA,
    "canceled": Suscripcion.Estado.CANCELADA,
}


class CheckoutEnCurso(PasarelaError):
    """Ya hay un checkout creado esperando webhook."""


class CambioDePlanRequerido(PasarelaError):
    """La organización ya paga una suscripción: debe cambiarla, no crear otra."""


class SuscripcionDuplicada(Exception):
    """Llegó un evento de una suscripción distinta a la trackeada."""


def organizacion_de(usuario) -> Organizacion | None:
    """Organización del usuario: la de su primera sede o, si no tiene, la única."""
    if usuario and usuario.is_authenticated:
        sede = usuario.sedes.select_related("organizacion").first()
        if sede:
            return sede.organizacion
    return Organizacion.objects.first()


def crear_suscripcion_trial(organizacion: Organizacion) -> Suscripcion:
    hoy = timezone.localdate()
    suscripcion, _ = Suscripcion.objects.get_or_create(
        organizacion=organizacion,
        defaults={
            "estado": Suscripcion.Estado.PRUEBA,
            "prueba_hasta": hoy + timedelta(days=settings.SUSCRIPCION_DIAS_PRUEBA),
        },
    )
    return suscripcion


def obtener_suscripcion(organizacion: Organizacion) -> Suscripcion:
    suscripcion = Suscripcion.objects.filter(organizacion=organizacion).first()
    if suscripcion is None:
        suscripcion = crear_suscripcion_trial(organizacion)
    return suscripcion


def iniciar_checkout(
    organizacion: Organizacion, plan: Plan, ciclo: str
) -> dict:
    if not plan.activo:
        raise PasarelaError("El plan seleccionado no está disponible.")
    if ciclo not in Plan.Ciclo.values:
        raise PasarelaError("Ciclo de cobro inválido.")
    suscripcion = obtener_suscripcion(organizacion)

    if suscripcion.suscripcion_externa_id and suscripcion.estado in (
        Suscripcion.Estado.ACTIVA,
        Suscripcion.Estado.PRUEBA,
        Suscripcion.Estado.MOROSA,
    ):
        raise CambioDePlanRequerido(
            "Esta organización ya tiene una suscripción activa. Usa el cambio "
            "de plan en lugar de un pago nuevo."
        )
    if (
        suscripcion.checkout_pendiente_en
        and suscripcion.checkout_pendiente_en
        > timezone.now() - timedelta(minutes=settings.SUSCRIPCION_MINUTOS_CHECKOUT)
    ):
        raise CheckoutEnCurso(
            "Ya hay un pago en curso. Espera unos minutos o revisa el estado "
            "de la suscripción antes de intentarlo de nuevo."
        )

    pasarela = obtener_pasarela()
    base = settings.FRONTEND_URL.rstrip("/")
    checkout = pasarela.crear_checkout(
        suscripcion=suscripcion,
        plan=plan,
        ciclo=ciclo,
        url_exito=f"{base}/suscripcion?pago=exito",
        url_cancelar=f"{base}/suscripcion?pago=cancelado",
    )
    if checkout.id_externo:
        suscripcion.checkout_pendiente_id = checkout.id_externo
        suscripcion.checkout_pendiente_en = timezone.now()
        suscripcion.save(
            update_fields=["checkout_pendiente_id", "checkout_pendiente_en"]
        )
    return {
        "url": checkout.url,
        "manual": checkout.manual,
        "pasarela": pasarela.nombre,
        "plan": plan,
        "ciclo": ciclo,
    }


def _validar_cambio(suscripcion: Suscripcion, plan: Plan, ciclo: str):
    if not plan.activo:
        raise PasarelaError("El plan seleccionado no está disponible.")
    if ciclo not in Plan.Ciclo.values:
        raise PasarelaError("Ciclo de cobro inválido.")
    if not suscripcion.puede_cambiar:
        raise PasarelaError(
            "No hay una suscripción de pago activa. Completa primero el checkout."
        )
    if not suscripcion.acceso_permitido:
        raise PasarelaError(
            "La suscripción está vencida. Realiza un pago para reactivarla."
        )
    precio = plan.price_externo(ciclo)
    if not precio:
        raise PasarelaError(
            "El plan no tiene configurado el precio de Paddle para este ciclo."
        )
    if suscripcion.price_externo_id == precio:
        raise PasarelaError("Ese ya es el plan y ciclo actual.")


def previsualizar_cambio(
    organizacion: Organizacion, plan: Plan, ciclo: str
) -> dict:
    suscripcion = obtener_suscripcion(organizacion)
    _validar_cambio(suscripcion, plan, ciclo)
    return obtener_pasarela().previsualizar_cambio(
        suscripcion=suscripcion, plan=plan, ciclo=ciclo
    )


def cambiar_plan(
    organizacion: Organizacion, plan: Plan, ciclo: str
) -> Suscripcion:
    suscripcion = obtener_suscripcion(organizacion)
    _validar_cambio(suscripcion, plan, ciclo)
    resultado = obtener_pasarela().cambiar_plan(
        suscripcion=suscripcion, plan=plan, ciclo=ciclo
    )

    with transaction.atomic():
        if resultado.get("suscripcion_externa_id"):
            suscripcion.suscripcion_externa_id = resultado["suscripcion_externa_id"]
        if resultado.get("cliente_externo_id"):
            suscripcion.cliente_externo_id = resultado["cliente_externo_id"]
        estado = ESTADOS_EXTERNOS.get(resultado.get("estado_externo", ""))
        if estado:
            suscripcion.estado = estado
        if resultado.get("price_externo_id"):
            suscripcion.price_externo_id = resultado["price_externo_id"]
        _aplicar_periodo(suscripcion, resultado)
        suscripcion.aplicar_plan(plan)
        suscripcion.cancelar_al_final = False
        suscripcion.checkout_pendiente_id = ""
        suscripcion.checkout_pendiente_en = None
        suscripcion.save()
    return suscripcion


def saldo_credito(organizacion: Organizacion) -> list[dict]:
    suscripcion = obtener_suscripcion(organizacion)
    if not suscripcion.puede_cambiar:
        return []
    return obtener_pasarela().saldo_credito(suscripcion=suscripcion)


def activar_manual(
    organizacion: Organizacion,
    plan: Plan,
    ciclo: str,
    *,
    dias: int | None = None,
    nota: str = "",
) -> Suscripcion:
    """Activa una suscripción sin pasarela. Solo para demo o mientras Paddle aprueba."""
    suscripcion = obtener_suscripcion(organizacion)
    hoy = timezone.localdate()
    periodo = dias or (365 if ciclo == Plan.Ciclo.ANUAL else 30)
    with transaction.atomic():
        suscripcion.estado = Suscripcion.Estado.ACTIVA
        suscripcion.periodo_inicio = hoy
        suscripcion.periodo_fin = hoy + timedelta(days=periodo)
        suscripcion.prueba_hasta = None
        suscripcion.cancelar_al_final = False
        suscripcion.pasarela = "manual"
        suscripcion.suscripcion_externa_id = ""
        suscripcion.price_externo_id = plan.price_externo(ciclo)
        suscripcion.aplicar_plan(plan)
        suscripcion.save()

        total = plan.precio(ciclo)
        FacturaSuscripcion.objects.create(
            suscripcion=suscripcion,
            periodo_inicio=suscripcion.periodo_inicio,
            periodo_fin=suscripcion.periodo_fin,
            subtotal=total,
            impuesto=Decimal("0"),
            total=total,
            moneda=plan.moneda,
            estado=FacturaSuscripcion.Estado.PAGADA,
            externa_id=f"manual-{uuid.uuid4().hex}",
            url_pdf="",
        )
    return suscripcion


def _suscripcion_del_evento(evento: dict) -> Suscripcion:
    consulta = Suscripcion.objects.select_related("organizacion", "plan")
    suscripcion = None
    if evento.get("suscripcion_externa_id"):
        suscripcion = consulta.filter(
            suscripcion_externa_id=evento["suscripcion_externa_id"]
        ).first()
    if suscripcion is None and evento.get("organizacion_id"):
        suscripcion = consulta.filter(
            organizacion_id=evento["organizacion_id"]
        ).first()
    if suscripcion is None and evento.get("cliente_externo_id"):
        suscripcion = consulta.filter(
            cliente_externo_id=evento["cliente_externo_id"]
        ).first()
    if suscripcion is None:
        raise ValueError(
            "No se pudo asociar el evento a una suscripción "
            "(revisa custom_data.organizacion_id)."
        )

    sub_id = evento.get("suscripcion_externa_id")
    guardado = suscripcion.suscripcion_externa_id
    if sub_id and guardado and sub_id != guardado:
        # Solo se permite reemplazar la suscripción externa si la anterior
        # estaba cancelada/vencida y llega una activación nueva. Cualquier otro
        # evento de una suscripción distinta se ignora para no pisar el estado.
        reactivacion = (
            evento.get("tipo") == "suscripcion"
            and evento.get("estado_externo") in ("active", "trialing")
            and suscripcion.estado_efectivo
            in (Suscripcion.Estado.VENCIDA, Suscripcion.Estado.CANCELADA)
        )
        if not reactivacion:
            raise SuscripcionDuplicada(
                f"Llegó un evento de la suscripción {sub_id}, pero la organización "
                f"ya está vinculada a {guardado}. Revisa si hay dos suscripciones "
                "cobrándose en la pasarela."
            )
    return suscripcion


def _plan_por_precio(price_id: str) -> Plan | None:
    if not price_id:
        return None
    return Plan.objects.filter(
        Q(price_externo_mensual=price_id) | Q(price_externo_anual=price_id)
    ).first()


def _aplicar_periodo(suscripcion: Suscripcion, evento: dict):
    if evento.get("periodo_inicio"):
        suscripcion.periodo_inicio = evento["periodo_inicio"]
    if evento.get("periodo_fin"):
        suscripcion.periodo_fin = evento["periodo_fin"]


def _factura_del_evento(suscripcion: Suscripcion, datos: dict):
    externa = datos.get("externa_id")
    if not externa:
        return None
    factura, _ = FacturaSuscripcion.objects.update_or_create(
        externa_id=externa,
        defaults={
            "suscripcion": suscripcion,
            "periodo_inicio": datos.get("periodo_inicio"),
            "periodo_fin": datos.get("periodo_fin"),
            "subtotal": Decimal(str(datos.get("subtotal") or "0")),
            "impuesto": Decimal(str(datos.get("impuesto") or "0")),
            "total": Decimal(str(datos.get("total") or "0")),
            "moneda": datos.get("moneda") or settings.SUSCRIPCION_MONEDA,
            "estado": datos.get("estado") or FacturaSuscripcion.Estado.PENDIENTE,
        },
    )
    return factura


def aplicar_evento(evento: dict, proveedor: str):
    """Aplica un evento ya verificado y normalizado sobre la base de datos."""
    suscripcion = _suscripcion_del_evento(evento)
    if evento.get("suscripcion_externa_id"):
        suscripcion.suscripcion_externa_id = evento["suscripcion_externa_id"]
    if evento.get("cliente_externo_id"):
        suscripcion.cliente_externo_id = evento["cliente_externo_id"]
    suscripcion.pasarela = proveedor

    tipo = evento.get("tipo")
    if tipo == "suscripcion":
        estado = ESTADOS_EXTERNOS.get(evento.get("estado_externo", ""))
        if estado:
            suscripcion.estado = estado
        if estado == Suscripcion.Estado.PRUEBA:
            _aplicar_periodo(suscripcion, evento)
            if evento.get("periodo_fin"):
                suscripcion.prueba_hasta = evento["periodo_fin"]
        else:
            _aplicar_periodo(suscripcion, evento)
        if evento.get("price_externo_id"):
            suscripcion.price_externo_id = evento["price_externo_id"]
            plan = _plan_por_precio(evento["price_externo_id"])
            if plan is not None:
                suscripcion.aplicar_plan(plan)
        if suscripcion.estado == Suscripcion.Estado.CANCELADA:
            suscripcion.cancelar_al_final = True
        else:
            suscripcion.cancelar_al_final = False
    elif tipo == "pago_completado":
        _aplicar_periodo(suscripcion, evento)
        if evento.get("factura"):
            _factura_del_evento(suscripcion, evento["factura"])
        total = Decimal(str((evento.get("factura") or {}).get("total") or "0"))
        hoy = timezone.localdate()
        if total > 0 and (
            suscripcion.estado in (Suscripcion.Estado.MOROSA, Suscripcion.Estado.VENCIDA)
            or (
                suscripcion.estado == Suscripcion.Estado.PRUEBA
                and (suscripcion.prueba_hasta is None or suscripcion.prueba_hasta <= hoy)
            )
        ):
            suscripcion.estado = Suscripcion.Estado.ACTIVA
        if total > 0:
            suscripcion.cancelar_al_final = False
    elif tipo == "pago_fallido":
        suscripcion.estado = Suscripcion.Estado.MOROSA
        if evento.get("factura"):
            _factura_del_evento(suscripcion, evento["factura"])
    elif tipo == "reembolso" and evento.get("factura"):
        FacturaSuscripcion.objects.filter(
            externa_id=evento["factura"].get("externa_id")
        ).update(estado=FacturaSuscripcion.Estado.REEMBOLSADA)

    suscripcion.checkout_pendiente_id = ""
    suscripcion.checkout_pendiente_en = None
    suscripcion.save()


def procesar_webhook(proveedor: str, request) -> tuple[EventoPasarela, bool, bool]:
    """Verifica, guarda y aplica un webhook. Devuelve (evento, duplicado, ignorado)."""
    pasarela = obtener_pasarela(proveedor)
    payload = pasarela.verificar_webhook(request)
    evento_normalizado = pasarela.normalizar_evento(payload)
    evento_id = evento_normalizado.get("evento_id")
    if not evento_id:
        raise WebhookInvalido("El webhook no trae event_id.")

    evento, creado = EventoPasarela.objects.get_or_create(
        evento_id=evento_id,
        defaults={
            "proveedor": proveedor,
            "tipo": evento_normalizado.get("tipo_evento", ""),
            "payload": payload,
        },
    )
    if not creado and evento.procesado_en:
        return evento, True, False

    try:
        with transaction.atomic():
            aplicar_evento(evento_normalizado, proveedor)
        evento.procesado_en = timezone.now()
        evento.error = ""
        evento.save(update_fields=["procesado_en", "error"])
    except SuscripcionDuplicada as exc:
        evento.error = str(exc)
        evento.procesado_en = timezone.now()
        evento.save(update_fields=["procesado_en", "error"])
        return evento, False, True
    except Exception as exc:
        evento.error = str(exc)
        evento.save(update_fields=["error"])
        raise
    return evento, False, False
