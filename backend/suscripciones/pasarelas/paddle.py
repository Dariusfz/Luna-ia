"""Pasarela Paddle (merchant of record).

Documentación usada:
- Sandbox: https://sandbox-api.paddle.com (API key contiene `_sdbx`)
- Producción: https://api.paddle.com
- Checkout: POST /transactions
- Portal: POST /customers/{id}/portal-sessions
- Webhooks: cabecera `Paddle-Signature: ts=...;h1=...` (HMAC-SHA256 de "ts:cuerpo")
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import time
from datetime import datetime

import httpx
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .base import CheckoutCreado, PasarelaBase, PasarelaError, WebhookInvalido

logger = logging.getLogger(__name__)

# Claves del caché de IPs de Paddle (una hora; la lista puede cambiar).
_CACHE_IPS_SEGUNDOS = 3600


def _ip_cliente(request) -> str:
    """IP real del cliente detrás del túnel de Cloudflare y Caddy.

    Cloudflare rellena `CF-Connecting-IP`, que Caddy reenvía sin tocar. El
    túnel es la única entrada pública, así que esa cabecera es de confianza.
    """
    for cabecera in ("CF-Connecting-IP", "X-Forwarded-For"):
        valor = request.headers.get(cabecera, "")
        if valor:
            return valor.split(",")[0].strip()
    return (request.META.get("REMOTE_ADDR") or "").strip()


def _fecha(valor: str | None):
    if not valor:
        return None
    try:
        momento = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None
    if timezone.is_naive(momento):
        momento = timezone.make_aware(momento, timezone.utc)
    return timezone.localtime(momento).date()


def _dinero(valor) -> str:
    """Paddle envía importes en la unidad mínima (centavos) como texto."""
    try:
        return f"{int(valor) / 100:.2f}"
    except (TypeError, ValueError):
        return "0.00"


class PaddlePasarela(PasarelaBase):
    nombre = "paddle"

    def _base_url(self) -> str:
        if settings.PASARELA_API_URL:
            return settings.PASARELA_API_URL.rstrip("/")
        if settings.PASARELA_MODO == "produccion":
            return "https://api.paddle.com"
        return "https://sandbox-api.paddle.com"

    def _request(self, metodo: str, ruta: str, datos: dict | None = None) -> dict:
        if not settings.PASARELA_API_KEY:
            raise PasarelaError(
                "Falta PASARELA_API_KEY: configura las credenciales de Paddle."
            )
        try:
            respuesta = httpx.request(
                metodo,
                f"{self._base_url()}{ruta}",
                json=datos,
                headers={
                    "Authorization": f"Bearer {settings.PASARELA_API_KEY}",
                    "Content-Type": "application/json",
                },
                timeout=20,
            )
        except httpx.HTTPError as exc:
            raise PasarelaError(f"No se pudo contactar a Paddle: {exc}") from exc

        cuerpo = {}
        try:
            cuerpo = respuesta.json()
        except ValueError:
            pass
        if respuesta.status_code >= 400:
            detalle = cuerpo.get("error", {}).get("detail") or cuerpo.get("detail")
            raise PasarelaError(
                detalle or f"Paddle respondió {respuesta.status_code}."
            )
        return cuerpo

    def _post(self, ruta: str, datos: dict) -> dict:
        return self._request("POST", ruta, datos)

    def crear_checkout(
        self, *, suscripcion, plan, ciclo: str, url_exito: str, url_cancelar: str
    ) -> CheckoutCreado:
        precio = plan.price_externo(ciclo)
        if not precio:
            raise PasarelaError(
                "El plan no tiene configurado el precio de Paddle para este ciclo. "
                "Agrégalo en el admin de planes."
            )
        datos = {
            "items": [{"price_id": precio, "quantity": 1}],
            "custom_data": {"organizacion_id": str(suscripcion.organizacion_id)},
            "collection_mode": "automatic",
        }
        cuerpo = self._post("/transactions", datos)
        data = cuerpo.get("data") or {}
        url = (data.get("checkout") or {}).get("url")
        if not url:
            raise PasarelaError("Paddle no devolvió una URL de checkout.")
        return CheckoutCreado(url=url, id_externo=data.get("id"))

    def crear_portal(self, *, suscripcion) -> str:
        if not suscripcion.cliente_externo_id:
            raise PasarelaError(
                "La suscripción todavía no tiene un cliente en Paddle. "
                "Completa primero el primer pago."
            )
        cuerpo = self._post(
            f"/customers/{suscripcion.cliente_externo_id}/portal-sessions", {}
        )
        urls = (cuerpo.get("data") or {}).get("urls") or {}
        url = (urls.get("general") or {}).get("overview")
        if not url:
            raise PasarelaError("Paddle no devolvió una URL del portal de cliente.")
        return url

    def _payload_cambio(self, plan, ciclo: str, modo: str) -> dict:
        precio = plan.price_externo(ciclo)
        if not precio:
            raise PasarelaError(
                "El plan no tiene configurado el precio de Paddle para este ciclo."
            )
        return {
            "items": [{"price_id": precio, "quantity": 1}],
            "proration_billing_mode": modo,
        }

    def _estado_remoto(self, suscripcion) -> dict:
        if not suscripcion.suscripcion_externa_id:
            raise PasarelaError(
                "La suscripción todavía no tiene un identificador en Paddle."
            )
        cuerpo = self._request(
            "GET", f"/subscriptions/{suscripcion.suscripcion_externa_id}"
        )
        return cuerpo.get("data") or {}

    def _modo_prorrateo(self, suscripcion) -> str:
        """En trial Paddle no permite cobrar el cambio: se aplica sin facturar."""
        if self._estado_remoto(suscripcion).get("status") == "trialing":
            return "do_not_bill"
        return settings.SUSCRIPCION_PRORRATEO_MODO

    def _normalizar_suscripcion(self, data: dict) -> dict:
        periodo = data.get("current_billing_period") or {}
        items = data.get("items") or []
        precio = ""
        if items:
            precio = (items[0].get("price") or {}).get("id", "")
        return {
            "suscripcion_externa_id": data.get("id"),
            "cliente_externo_id": data.get("customer_id"),
            "estado_externo": data.get("status", ""),
            "price_externo_id": precio,
            "periodo_inicio": _fecha(periodo.get("starts_at")),
            "periodo_fin": _fecha(periodo.get("ends_at") or data.get("next_billed_at")),
        }

    def previsualizar_cambio(self, *, suscripcion, plan, ciclo: str) -> dict:
        modo = self._modo_prorrateo(suscripcion)
        cuerpo = self._request(
            "PATCH",
            f"/subscriptions/{suscripcion.suscripcion_externa_id}/preview",
            self._payload_cambio(plan, ciclo, modo),
        )
        data = cuerpo.get("data") or {}
        inmediato = ((data.get("immediate_transaction") or {}).get("details") or {}).get(
            "totals"
        ) or {}
        siguiente = ((data.get("next_transaction") or {}).get("details") or {}).get(
            "totals"
        ) or {}
        recurrente = (data.get("recurring_transaction_details") or {}).get(
            "totals"
        ) or {}
        moneda = inmediato.get("currency_code") or settings.SUSCRIPCION_MONEDA
        return {
            "total_inmediato": _dinero(inmediato.get("total")),
            "credito_aplicado": _dinero(inmediato.get("credit")),
            "monto_a_pagar": _dinero(inmediato.get("grand_total")),
            "credito_generado": _dinero(inmediato.get("credit_to_balance")),
            "moneda": moneda,
            "siguiente_total": _dinero(siguiente.get("total")),
            "siguiente_moneda": siguiente.get("currency_code") or moneda,
            "renovacion_total": _dinero(recurrente.get("total")),
            "sin_cobro": modo == "do_not_bill",
        }

    def cambiar_plan(self, *, suscripcion, plan, ciclo: str) -> dict:
        modo = self._modo_prorrateo(suscripcion)
        cuerpo = self._request(
            "PATCH",
            f"/subscriptions/{suscripcion.suscripcion_externa_id}",
            self._payload_cambio(plan, ciclo, modo),
        )
        return self._normalizar_suscripcion(cuerpo.get("data") or {})

    def saldo_credito(self, *, suscripcion) -> list[dict]:
        if not suscripcion.cliente_externo_id:
            return []
        cuerpo = self._request(
            "GET", f"/customers/{suscripcion.cliente_externo_id}/credit-balances"
        )
        saldos = []
        for fila in cuerpo.get("data") or []:
            balance = fila.get("balance") or {}
            saldos.append(
                {
                    "moneda": fila.get("currency_code") or settings.SUSCRIPCION_MONEDA,
                    "disponible": _dinero(balance.get("available")),
                    "reservado": _dinero(balance.get("reserved")),
                    "usado": _dinero(balance.get("used")),
                }
            )
        return saldos

    def _ips_permitidas(self) -> list[str]:
        """CIDR de Paddle vigentes. Fuente de verdad: {base}/ips, cacheada 1 h."""
        clave = f"paddle_ips:{self._base_url()}"
        guardadas = cache.get(clave)
        if guardadas is not None:
            return guardadas
        try:
            respuesta = httpx.get(f"{self._base_url()}/ips", timeout=10)
            respuesta.raise_for_status()
            cidrs = list(respuesta.json().get("data", {}).get("ipv4_cidrs") or [])
        except (httpx.HTTPError, ValueError) as exc:
            # Ante un fallo de red no se bloquea el webhook: la firma HMAC sigue
            # siendo la autenticación real. Se reintenta en la próxima entrega.
            logger.warning("No se pudieron leer las IPs de Paddle: %s", exc)
            return []
        cache.set(clave, cidrs, _CACHE_IPS_SEGUNDOS)
        return cidrs

    def _verificar_ip(self, request) -> None:
        if not settings.PASARELA_WEBHOOK_IP_ALLOWLIST:
            return
        cidrs = self._ips_permitidas()
        if not cidrs:
            return
        origen = _ip_cliente(request)
        try:
            ip = ipaddress.ip_address(origen)
            permitida = any(
                ip in ipaddress.ip_network(cidr, strict=False) for cidr in cidrs
            )
        except ValueError:
            permitida = False
        if not permitida:
            raise WebhookInvalido(
                f"El webhook llegó desde una IP no autorizada ({origen})."
            )

    def verificar_webhook(self, request) -> dict:
        self._verificar_ip(request)
        secreto = settings.PASARELA_WEBHOOK_SECRET
        if not secreto:
            raise WebhookInvalido(
                "Falta PASARELA_WEBHOOK_SECRET: no se pueden validar los webhooks."
            )
        cabecera = request.headers.get("Paddle-Signature", "")
        partes = {}
        for trozo in cabecera.split(";"):
            if "=" in trozo:
                clave, valor = trozo.split("=", 1)
                partes.setdefault(clave.strip(), []).append(valor.strip())
        try:
            marca = int(partes["ts"][0])
        except (KeyError, ValueError) as exc:
            raise WebhookInvalido("Firma de webhook ausente o inválida.") from exc

        if abs(int(time.time()) - marca) > settings.PASARELA_WEBHOOK_TOLERANCIA:
            raise WebhookInvalido("El webhook es demasiado antiguo.")

        cuerpo = request.body.decode("utf-8")
        esperado = hmac.new(
            secreto.encode("utf-8"),
            f"{marca}:{cuerpo}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        firmas = partes.get("h1", [])
        if not any(hmac.compare_digest(esperado, firma) for firma in firmas):
            raise WebhookInvalido("La firma del webhook no coincide.")

        try:
            payload = request.data
        except Exception as exc:  # pragma: no cover - DRF ya parsea JSON
            raise WebhookInvalido("El cuerpo del webhook no es JSON.") from exc
        if not isinstance(payload, dict):
            raise WebhookInvalido("El cuerpo del webhook no es un objeto JSON.")
        return payload

    def normalizar_evento(self, payload: dict) -> dict:
        tipo_evento = payload.get("event_type", "")
        data = payload.get("data") or {}
        evento = {
            "evento_id": payload.get("event_id") or payload.get("notification_id"),
            "tipo_evento": tipo_evento,
            "tipo": "otro",
            "organizacion_id": None,
            "suscripcion_externa_id": None,
            "cliente_externo_id": None,
            "price_externo_id": None,
            "estado_externo": "",
            "periodo_inicio": None,
            "periodo_fin": None,
            "factura": None,
        }

        custom = data.get("custom_data") or {}
        try:
            evento["organizacion_id"] = int(custom.get("organizacion_id"))
        except (TypeError, ValueError):
            evento["organizacion_id"] = None

        if tipo_evento.startswith("subscription."):
            periodo = data.get("current_billing_period") or {}
            items = data.get("items") or []
            precio = ""
            if items:
                precio = (items[0].get("price") or {}).get("id", "")
            evento.update(
                tipo="suscripcion",
                suscripcion_externa_id=data.get("id"),
                cliente_externo_id=data.get("customer_id"),
                price_externo_id=precio,
                estado_externo=data.get("status", ""),
                periodo_inicio=_fecha(periodo.get("starts_at")),
                periodo_fin=_fecha(periodo.get("ends_at") or data.get("next_billed_at")),
            )
        elif tipo_evento in ("transaction.completed", "transaction.payment_failed"):
            totales = (data.get("details") or {}).get("totals") or {}
            periodo = data.get("billing_period") or {}
            evento.update(
                tipo=(
                    "pago_completado"
                    if tipo_evento == "transaction.completed"
                    else "pago_fallido"
                ),
                suscripcion_externa_id=data.get("subscription_id"),
                cliente_externo_id=data.get("customer_id"),
                periodo_inicio=_fecha(periodo.get("starts_at")),
                periodo_fin=_fecha(periodo.get("ends_at")),
                factura={
                    "externa_id": data.get("id"),
                    "estado": (
                        "pagada"
                        if tipo_evento == "transaction.completed"
                        else "fallida"
                    ),
                    "subtotal": _dinero(totales.get("subtotal")),
                    "impuesto": _dinero(totales.get("tax")),
                    "total": _dinero(totales.get("total")),
                    "moneda": totales.get("currency_code") or settings.SUSCRIPCION_MONEDA,
                    "periodo_inicio": _fecha(periodo.get("starts_at")),
                    "periodo_fin": _fecha(periodo.get("ends_at")),
                },
            )
        elif tipo_evento.startswith("adjustment."):
            datos = data.get("totals") or {}
            evento.update(
                tipo="reembolso",
                suscripcion_externa_id=data.get("subscription_id"),
                cliente_externo_id=data.get("customer_id"),
                factura={
                    "externa_id": data.get("transaction_id") or data.get("id"),
                    "estado": "reembolsada",
                    "subtotal": _dinero(datos.get("subtotal")),
                    "impuesto": _dinero(datos.get("tax")),
                    "total": _dinero(datos.get("total")),
                    "moneda": datos.get("currency_code") or settings.SUSCRIPCION_MONEDA,
                },
            )
        return evento
