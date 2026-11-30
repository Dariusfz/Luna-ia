"""Pasarela manual: no mueve dinero. Sirve para desarrollo y para activar clientes
cuando la cuenta de Paddle aún está en revisión. La activación y los cambios de
plan los hace un admin; el prorrateo es simulado (sin cobro real)."""

from datetime import timedelta

from django.utils import timezone

from .base import CheckoutCreado, PasarelaBase, PasarelaError


class ManualPasarela(PasarelaBase):
    nombre = "manual"

    def crear_checkout(
        self, *, suscripcion, plan, ciclo: str, url_exito: str, url_cancelar: str
    ) -> CheckoutCreado:
        return CheckoutCreado(url=None, manual=True)

    def crear_portal(self, *, suscripcion) -> str:
        raise PasarelaError(
            "El modo manual no tiene portal de pagos. Usa el admin de suscripciones."
        )

    def previsualizar_cambio(self, *, suscripcion, plan, ciclo: str) -> dict:
        return {
            "total_inmediato": "0.00",
            "credito_aplicado": "0.00",
            "monto_a_pagar": "0.00",
            "credito_generado": "0.00",
            "moneda": plan.moneda,
            "siguiente_total": "0.00",
            "siguiente_moneda": plan.moneda,
            "renovacion_total": plan.precio(ciclo),
            "sin_cobro": False,
        }

    def cambiar_plan(self, *, suscripcion, plan, ciclo: str) -> dict:
        hoy = timezone.localdate()
        dias = 365 if ciclo == "anual" else 30
        return {
            "suscripcion_externa_id": suscripcion.suscripcion_externa_id,
            "cliente_externo_id": suscripcion.cliente_externo_id,
            "estado_externo": "active",
            "price_externo_id": plan.price_externo(ciclo),
            "periodo_inicio": hoy,
            "periodo_fin": hoy + timedelta(days=dias),
        }

    def saldo_credito(self, *, suscripcion) -> list[dict]:
        return []

    def verificar_webhook(self, request) -> dict:
        raise PasarelaError("El modo manual no recibe webhooks.")

    def normalizar_evento(self, payload: dict) -> dict:
        raise PasarelaError("El modo manual no procesa eventos.")
