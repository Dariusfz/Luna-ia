from dataclasses import dataclass


class PasarelaError(Exception):
    """Error controlado al hablar con la pasarela (se responde 400/502 al cliente)."""


class WebhookInvalido(Exception):
    """Firma inválida o payload que no se puede interpretar."""


@dataclass
class CheckoutCreado:
    url: str | None
    id_externo: str | None = None
    manual: bool = False


class PasarelaBase:
    """Contrato mínimo para cambiar de proveedor sin tocar el dominio."""

    nombre = "base"

    def crear_checkout(
        self, *, suscripcion, plan, ciclo: str, url_exito: str, url_cancelar: str
    ) -> CheckoutCreado:
        raise NotImplementedError

    def crear_portal(self, *, suscripcion) -> str:
        raise NotImplementedError

    def previsualizar_cambio(self, *, suscripcion, plan, ciclo: str) -> dict:
        raise NotImplementedError

    def cambiar_plan(self, *, suscripcion, plan, ciclo: str) -> dict:
        raise NotImplementedError

    def saldo_credito(self, *, suscripcion) -> list[dict]:
        raise NotImplementedError

    def verificar_webhook(self, request) -> dict:
        raise NotImplementedError

    def normalizar_evento(self, payload: dict) -> dict:
        raise NotImplementedError
