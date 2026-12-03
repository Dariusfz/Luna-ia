import hashlib
import hmac
import json
import time
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from sedes.models import Organizacion, Sede
from users.models import Usuario

from documentos.models import Documento
from pacientes.models import Paciente

from .acceso import uso_usuarios
from .management.commands.crear_catalogo_paddle import CATALOGO, Command
from .models import EventoPasarela, FacturaSuscripcion, Plan, Suscripcion
from .pasarelas.base import WebhookInvalido
from .pasarelas.paddle import PaddlePasarela
from .services import activar_manual, crear_suscripcion_trial

SECRETO = "secreto-de-prueba"


def firmar(payload: dict, secreto: str = SECRETO):
    cuerpo = json.dumps(payload, separators=(",", ":"))
    marca = int(time.time())
    firma = hmac.new(
        secreto.encode("utf-8"),
        f"{marca}:{cuerpo}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return cuerpo, f"ts={marca};h1={firma}"


class CatalogoPaddleTests(SimpleTestCase):
    """El catálogo de Paddle usa los mismos precios del plan comercial."""

    def test_precios_base_coinciden_con_los_planes(self):
        self.assertEqual(CATALOGO["basico"]["mensual"], "5900")
        self.assertEqual(CATALOGO["basico"]["anual"], "59000")
        self.assertEqual(CATALOGO["profesional"]["mensual"], "11900")
        self.assertEqual(CATALOGO["profesional"]["anual"], "119000")
        self.assertEqual(CATALOGO["clinica"]["mensual"], "21900")
        self.assertEqual(CATALOGO["clinica"]["anual"], "219000")

    def test_payload_mensual_lleva_prueba_y_overrides(self):
        plan = Plan(codigo="basico", nombre="Básico", producto_externo_id="pro_x")
        payload = Command()._payload_precio(plan, CATALOGO["basico"], "mensual", 7)
        self.assertEqual(payload["unit_price"], {"amount": "5900", "currency_code": "USD"})
        self.assertEqual(payload["billing_cycle"], {"interval": "month", "frequency": 1})
        self.assertEqual(
            payload["trial_period"],
            {"interval": "day", "frequency": 7, "requires_payment_method": True},
        )
        paises = {
            override["country_codes"][0]: override["unit_price"]
            for override in payload["unit_price_overrides"]
        }
        self.assertEqual(paises["GB"], {"amount": "4700", "currency_code": "GBP"})
        self.assertEqual(paises["IE"], {"amount": "5400", "currency_code": "EUR"})
        self.assertEqual(paises["AU"], {"amount": "9000", "currency_code": "AUD"})

    def test_payload_anual_usa_ciclo_anual(self):
        plan = Plan(codigo="clinica", nombre="Clínica", producto_externo_id="pro_x")
        payload = Command()._payload_precio(plan, CATALOGO["clinica"], "anual", 7)
        self.assertEqual(
            payload["billing_cycle"], {"interval": "year", "frequency": 1}
        )
        self.assertEqual(payload["unit_price"]["amount"], "219000")


class PlanesInicialesTests(TestCase):
    def test_precios_por_plan(self):
        """Precios comerciales definitivos (migración 0010)."""
        esperado = {
            "basico": ("59.00", "590.00"),
            "profesional": ("119.00", "1190.00"),
            "clinica": ("219.00", "2190.00"),
        }
        for codigo, (mensual, anual) in esperado.items():
            plan = Plan.objects.get(codigo=codigo)
            self.assertEqual(str(plan.precio_mensual), mensual)
            self.assertEqual(str(plan.precio_anual), anual)

    def test_limites_de_tokens_por_plan(self):
        self.assertEqual(
            Plan.objects.get(codigo="basico").limite_tokens_llm, 2_000_000
        )
        self.assertEqual(
            Plan.objects.get(codigo="profesional").limite_tokens_llm, 10_000_000
        )
        self.assertEqual(
            Plan.objects.get(codigo="clinica").limite_tokens_llm, 25_000_000
        )


class SuscripcionInicialTests(TestCase):
    def test_organizacion_nueva_crea_prueba(self):
        org = Organizacion.objects.create(nombre="Clínica")
        suscripcion = Suscripcion.objects.get(organizacion=org)
        self.assertEqual(suscripcion.estado, Suscripcion.Estado.PRUEBA)
        self.assertEqual(
            suscripcion.prueba_hasta,
            timezone.localdate() + timedelta(days=14),
        )
        self.assertTrue(suscripcion.acceso_permitido)

    def test_crear_suscripcion_es_idempotente(self):
        org = Organizacion.objects.create(nombre="Clínica")
        crear_suscripcion_trial(org)
        self.assertEqual(Suscripcion.objects.filter(organizacion=org).count(), 1)


class EstadoEfectivoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organizacion.objects.create(nombre="Clínica")
        cls.suscripcion = Suscripcion.objects.get(organizacion=cls.org)

    def test_prueba_vencida_no_da_acceso(self):
        self.suscripcion.estado = Suscripcion.Estado.PRUEBA
        self.suscripcion.prueba_hasta = timezone.localdate() - timedelta(days=1)
        self.suscripcion.save()
        self.assertEqual(
            self.suscripcion.estado_efectivo, Suscripcion.Estado.VENCIDA
        )
        self.assertFalse(self.suscripcion.acceso_permitido)

    def test_morosa_respeta_gracia(self):
        self.suscripcion.estado = Suscripcion.Estado.MOROSA
        self.suscripcion.periodo_fin = timezone.localdate() - timedelta(days=3)
        self.suscripcion.save()
        self.assertEqual(
            self.suscripcion.estado_efectivo, Suscripcion.Estado.MOROSA
        )
        self.assertTrue(self.suscripcion.acceso_permitido)

    def test_morosa_fuera_de_gracia(self):
        self.suscripcion.estado = Suscripcion.Estado.MOROSA
        self.suscripcion.periodo_fin = timezone.localdate() - timedelta(days=10)
        self.suscripcion.save()
        self.assertEqual(
            self.suscripcion.estado_efectivo, Suscripcion.Estado.VENCIDA
        )
        self.assertFalse(self.suscripcion.acceso_permitido)

    def test_cancelada_conserva_acceso_hasta_fin_de_periodo(self):
        self.suscripcion.estado = Suscripcion.Estado.CANCELADA
        self.suscripcion.periodo_fin = timezone.localdate() + timedelta(days=5)
        self.suscripcion.save()
        self.assertTrue(self.suscripcion.acceso_permitido)


class BaseSuscripcionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organizacion.objects.create(nombre="Clínica")
        cls.sede = Sede.objects.create(organizacion=cls.org, nombre="Sede A")
        cls.admin = Usuario.objects.create_user(
            "admin", password="x-Clave-2026!", rol="admin"
        )
        cls.admin.sedes.set([cls.sede])
        cls.recep = Usuario.objects.create_user(
            "recep", password="x-Clave-2026!", rol="recepcionista"
        )
        cls.recep.sedes.set([cls.sede])
        cls.plan = Plan.objects.create(
            codigo="plan_prueba",
            nombre="Profesional",
            precio_mensual=Decimal("99.00"),
            precio_anual=Decimal("990.00"),
            limite_sedes=2,
            limite_usuarios=15,
            limite_tokens_llm=2_000_000,
            price_externo_mensual="pri_mensual",
            price_externo_anual="pri_anual",
        )


class WebhookIpAllowlistTests(SimpleTestCase):
    """El webhook solo acepta IPs de la lista vigente de Paddle."""

    class _Peticion:
        def __init__(self, ip):
            self.headers = {"CF-Connecting-IP": ip}
            self.META = {}

    @override_settings(PASARELA_WEBHOOK_IP_ALLOWLIST=True)
    def test_ip_autorizada_pasa(self):
        with patch.object(
            PaddlePasarela, "_ips_permitidas", return_value=["34.237.3.244/32"]
        ):
            PaddlePasarela()._verificar_ip(self._Peticion("34.237.3.244"))

    @override_settings(PASARELA_WEBHOOK_IP_ALLOWLIST=True)
    def test_ip_desconocida_se_rechaza(self):
        with patch.object(
            PaddlePasarela, "_ips_permitidas", return_value=["34.237.3.244/32"]
        ):
            with self.assertRaises(WebhookInvalido):
                PaddlePasarela()._verificar_ip(self._Peticion("8.8.8.8"))

    @override_settings(PASARELA_WEBHOOK_IP_ALLOWLIST=True)
    def test_sin_lista_no_bloquea_la_firma(self):
        with patch.object(PaddlePasarela, "_ips_permitidas", return_value=[]):
            PaddlePasarela()._verificar_ip(self._Peticion("8.8.8.8"))


class ConfigPagoTests(TestCase):
    @override_settings(
        PASARELA_CLIENT_TOKEN="test_publico", PASARELA_MODO="sandbox"
    )
    def test_config_es_publica_y_devuelve_token(self):
        respuesta = APIClient().get("/api/suscripciones/config/")
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data["token"], "test_publico")
        self.assertEqual(respuesta.data["ambiente"], "sandbox")
        self.assertIsNone(respuesta.data["cliente_id"])
        self.assertTrue(respuesta.data["url_exito"].endswith("/suscripcion?pago=exito"))

    @override_settings(
        PASARELA_CLIENT_TOKEN="live_publico", PASARELA_MODO="produccion"
    )
    def test_config_no_declara_ambiente_en_produccion(self):
        respuesta = APIClient().get("/api/suscripciones/config/")
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data["ambiente"], "production")


class PasarelaFalsa:
    nombre = "fake"

    def previsualizar_cambio(self, *, suscripcion, plan, ciclo):
        return {
            "total_inmediato": "50.00",
            "credito_aplicado": "20.00",
            "monto_a_pagar": "30.00",
            "credito_generado": "0.00",
            "moneda": "USD",
            "siguiente_total": "99.00",
            "siguiente_moneda": "USD",
            "renovacion_total": "99.00",
        }

    def cambiar_plan(self, *, suscripcion, plan, ciclo):
        return {
            "suscripcion_externa_id": "sub_1",
            "cliente_externo_id": "ctm_1",
            "estado_externo": "active",
            "price_externo_id": plan.price_externo(ciclo),
            "periodo_inicio": date(2026, 11, 30),
            "periodo_fin": date(2026, 12, 30),
        }

    def saldo_credito(self, *, suscripcion):
        return [
            {
                "moneda": "USD",
                "disponible": "12.50",
                "reservado": "0.00",
                "usado": "0.00",
            }
        ]


class PaddleModoProrrateoTests(SimpleTestCase):
    @override_settings(SUSCRIPCION_PRORRATEO_MODO="prorated_immediately")
    def test_en_trial_no_cobra(self):
        from .pasarelas.paddle import PaddlePasarela

        pasarela = PaddlePasarela()
        with patch.object(
            pasarela, "_estado_remoto", return_value={"status": "trialing"}
        ):
            self.assertEqual(pasarela._modo_prorrateo(None), "do_not_bill")

    @override_settings(SUSCRIPCION_PRORRATEO_MODO="prorated_immediately")
    def test_fuera_de_trial_prorratea(self):
        from .pasarelas.paddle import PaddlePasarela

        pasarela = PaddlePasarela()
        with patch.object(
            pasarela, "_estado_remoto", return_value={"status": "active"}
        ):
            self.assertEqual(
                pasarela._modo_prorrateo(None), "prorated_immediately"
            )


class CheckoutTests(BaseSuscripcionTests):
    def setUp(self):
        self.cliente = APIClient()
        self.cliente.force_login(self.admin)

    def test_recepcionista_no_puede_pagar(self):
        self.cliente.force_login(self.recep)
        respuesta = self.cliente.post(
            "/api/suscripciones/checkout/",
            {"plan": self.plan.id, "ciclo": "mensual"},
            format="json",
        )
        self.assertEqual(respuesta.status_code, status.HTTP_403_FORBIDDEN)

    @override_settings(PASARELA_PROVEEDOR="manual")
    def test_checkout_manual_devuelve_aviso(self):
        respuesta = self.cliente.post(
            "/api/suscripciones/checkout/",
            {"plan": self.plan.id, "ciclo": "mensual"},
            format="json",
        )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertTrue(respuesta.data["manual"])
        self.assertIsNone(respuesta.data["url"])

    @override_settings(PASARELA_PROVEEDOR="paddle", PASARELA_API_KEY="")
    def test_checkout_paddle_sin_credenciales_falla_claro(self):
        respuesta = self.cliente.post(
            "/api/suscripciones/checkout/",
            {"plan": self.plan.id, "ciclo": "mensual"},
            format="json",
        )
        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("PASARELA_API_KEY", respuesta.data["detail"])

    def test_planes_requiere_sesion(self):
        anonimo = APIClient()
        respuesta = anonimo.get("/api/suscripciones/planes/")
        self.assertEqual(respuesta.status_code, status.HTTP_403_FORBIDDEN)

    def test_checkout_bloqueado_si_ya_hay_suscripcion_activa(self):
        suscripcion = Suscripcion.objects.get(organizacion=self.org)
        suscripcion.estado = Suscripcion.Estado.ACTIVA
        suscripcion.suscripcion_externa_id = "sub_1"
        suscripcion.periodo_fin = timezone.localdate() + timedelta(days=20)
        suscripcion.save()
        respuesta = self.cliente.post(
            "/api/suscripciones/checkout/",
            {"plan": self.plan.id, "ciclo": "mensual"},
            format="json",
        )
        self.assertEqual(respuesta.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(respuesta.data["codigo"], "cambio_plan_requerido")

    def test_checkout_bloqueado_si_hay_pago_en_curso(self):
        suscripcion = Suscripcion.objects.get(organizacion=self.org)
        suscripcion.checkout_pendiente_id = "txn_1"
        suscripcion.checkout_pendiente_en = timezone.now()
        suscripcion.save()
        respuesta = self.cliente.post(
            "/api/suscripciones/checkout/",
            {"plan": self.plan.id, "ciclo": "mensual"},
            format="json",
        )
        self.assertEqual(respuesta.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(respuesta.data["codigo"], "checkout_en_curso")


class CambioPlanTests(BaseSuscripcionTests):
    def setUp(self):
        self.cliente = APIClient()
        self.cliente.force_login(self.admin)
        self.suscripcion = Suscripcion.objects.get(organizacion=self.org)
        self.suscripcion.estado = Suscripcion.Estado.ACTIVA
        self.suscripcion.plan = self.plan
        self.suscripcion.price_externo_id = "pri_mensual"
        self.suscripcion.suscripcion_externa_id = "sub_1"
        self.suscripcion.cliente_externo_id = "ctm_1"
        self.suscripcion.periodo_fin = timezone.localdate() + timedelta(days=20)
        self.suscripcion.save()
        self.plan_nuevo = Plan.objects.create(
            codigo="plan_nuevo",
            nombre="Plan nuevo",
            precio_mensual=Decimal("149.00"),
            precio_anual=Decimal("1490.00"),
            price_externo_mensual="pri_nuevo_mensual",
            price_externo_anual="pri_nuevo_anual",
        )

    def test_preview_cambio_devuelve_prorrateo(self):
        with patch("suscripciones.services.obtener_pasarela") as fabrica:
            fabrica.return_value = PasarelaFalsa()
            respuesta = self.cliente.post(
                "/api/suscripciones/cambio/preview/",
                {"plan": self.plan_nuevo.id, "ciclo": "mensual"},
                format="json",
            )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data["monto_a_pagar"], "30.00")
        self.assertEqual(respuesta.data["credito_aplicado"], "20.00")

    def test_cambio_actualiza_plan_y_periodo(self):
        with patch("suscripciones.services.obtener_pasarela") as fabrica:
            fabrica.return_value = PasarelaFalsa()
            respuesta = self.cliente.post(
                "/api/suscripciones/cambio/",
                {"plan": self.plan_nuevo.id, "ciclo": "mensual"},
                format="json",
            )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data["plan"]["id"], self.plan_nuevo.id)
        self.assertEqual(respuesta.data["ciclo_actual"], "mensual")
        self.suscripcion.refresh_from_db()
        self.assertEqual(self.suscripcion.plan, self.plan_nuevo)
        self.assertEqual(self.suscripcion.price_externo_id, "pri_nuevo_mensual")
        self.assertEqual(self.suscripcion.periodo_fin, date(2026, 12, 30))

    def test_no_permite_cambiar_al_mismo_precio(self):
        respuesta = self.cliente.post(
            "/api/suscripciones/cambio/",
            {"plan": self.plan.id, "ciclo": "mensual"},
            format="json",
        )
        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("ya es el plan", respuesta.data["detail"])

    def test_bajada_bloqueada_si_hay_mas_sedes_que_el_plan_nuevo(self):
        extra = Sede.objects.create(
            organizacion=self.org, nombre="Sede extra para bajar de plan"
        )
        with patch("suscripciones.services.obtener_pasarela") as fabrica:
            respuesta = self.cliente.post(
                "/api/suscripciones/cambio/preview/",
                {"plan": self.plan_nuevo.id, "ciclo": "mensual"},
                format="json",
            )
        self.assertEqual(respuesta.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(respuesta.data["codigo"], "limites_excedidos")
        self.assertIn("1 sede", respuesta.data["detail"])
        fabrica.assert_not_called()

        extra.activa = False
        extra.save(update_fields=["activa"])
        with patch("suscripciones.services.obtener_pasarela") as fabrica:
            fabrica.return_value = PasarelaFalsa()
            respuesta = self.cliente.post(
                "/api/suscripciones/cambio/preview/",
                {"plan": self.plan_nuevo.id, "ciclo": "mensual"},
                format="json",
            )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)

    def test_bajada_bloqueada_si_el_almacenamiento_supera_el_plan_nuevo(self):
        self.plan.limite_almacenamiento_gb = 10
        self.plan.save(update_fields=["limite_almacenamiento_gb"])
        self.plan_nuevo.limite_almacenamiento_gb = 1
        self.plan_nuevo.save(update_fields=["limite_almacenamiento_gb"])
        paciente = Paciente.objects.create(
            nombres="Ana",
            apellidos="Prueba",
            direccion="Centro",
            sede_origen=self.sede,
        )
        Documento.objects.create(
            paciente=paciente,
            sede=self.sede,
            archivo="documentos/1/archivo.jpg",
            titulo="Radiografía",
            tamano_bytes=2 * 1024**3,
        )

        with patch("suscripciones.services.obtener_pasarela") as fabrica:
            respuesta = self.cliente.post(
                "/api/suscripciones/cambio/preview/",
                {"plan": self.plan_nuevo.id, "ciclo": "mensual"},
                format="json",
            )

        self.assertEqual(respuesta.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(respuesta.data["codigo"], "limites_excedidos")
        self.assertEqual(respuesta.data["almacenamiento"]["limite_gb"], 1)
        self.assertEqual(
            respuesta.data["almacenamiento"]["uso_bytes"], 2 * 1024**3
        )
        self.assertIn("2.00 GB", respuesta.data["detail"])
        fabrica.assert_not_called()

    def test_elige_sede_a_conservar_y_desactiva_la_otra(self):
        extra = Sede.objects.create(
            organizacion=self.org, nombre="Sede a desactivar"
        )
        with patch("suscripciones.services.obtener_pasarela") as fabrica:
            fabrica.return_value = PasarelaFalsa()
            vista = self.cliente.post(
                "/api/suscripciones/cambio/preview/",
                {
                    "plan": self.plan_nuevo.id,
                    "ciclo": "mensual",
                    "sedes_conservar": [self.sede.id],
                },
                format="json",
            )
        self.assertEqual(vista.status_code, status.HTTP_200_OK)
        extra.refresh_from_db()
        self.assertTrue(extra.activa)  # el preview no desactiva nada

        with patch("suscripciones.services.obtener_pasarela") as fabrica:
            fabrica.return_value = PasarelaFalsa()
            respuesta = self.cliente.post(
                "/api/suscripciones/cambio/",
                {
                    "plan": self.plan_nuevo.id,
                    "ciclo": "mensual",
                    "sedes_conservar": [self.sede.id],
                },
                format="json",
            )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        extra.refresh_from_db()
        self.sede.refresh_from_db()
        self.assertFalse(extra.activa)
        self.assertTrue(self.sede.activa)

    def test_no_permite_conservar_cantidad_incorrecta(self):
        extra = Sede.objects.create(organizacion=self.org, nombre="Sede extra 2")
        with patch("suscripciones.services.obtener_pasarela") as fabrica:
            fabrica.return_value = PasarelaFalsa()
            respuesta = self.cliente.post(
                "/api/suscripciones/cambio/preview/",
                {
                    "plan": self.plan_nuevo.id,
                    "ciclo": "mensual",
                    "sedes_conservar": [self.sede.id, extra.id],
                },
                format="json",
            )
        self.assertEqual(respuesta.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("exactamente 1", respuesta.data["detail"])

    def test_credito_devuelve_saldos(self):
        with patch("suscripciones.views.saldo_credito") as saldo:
            saldo.return_value = PasarelaFalsa().saldo_credito(suscripcion=None)
            respuesta = self.cliente.get("/api/suscripciones/credito/")
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data["saldos"][0]["disponible"], "12.50")


class ActivacionManualTests(BaseSuscripcionTests):
    def setUp(self):
        self.cliente = APIClient()
        self.cliente.force_login(self.admin)

    def test_activar_manual_aplica_plan_y_crea_factura(self):
        respuesta = self.cliente.post(
            "/api/suscripciones/activar/",
            {"plan": self.plan.id, "ciclo": "mensual"},
            format="json",
        )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data["estado"], Suscripcion.Estado.ACTIVA)

        self.org.refresh_from_db()
        self.assertEqual(self.org.limite_tokens_llm_mensual, 2_000_000)
        factura = FacturaSuscripcion.objects.get(suscripcion__organizacion=self.org)
        self.assertEqual(factura.total, Decimal("99.00"))
        self.assertEqual(factura.estado, FacturaSuscripcion.Estado.PAGADA)
        self.assertTrue(factura.numero.startswith("F-"))

    def test_recepcionista_no_puede_activar(self):
        self.cliente.force_login(self.recep)
        respuesta = self.cliente.post(
            "/api/suscripciones/activar/",
            {"plan": self.plan.id, "ciclo": "mensual"},
            format="json",
        )
        self.assertEqual(respuesta.status_code, status.HTTP_403_FORBIDDEN)


@override_settings(
    PASARELA_PROVEEDOR="paddle",
    PASARELA_MODO="sandbox",
    PASARELA_API_KEY="test_sdbx",
    PASARELA_WEBHOOK_SECRET=SECRETO,
    PASARELA_WEBHOOK_IP_ALLOWLIST=False,
)
class WebhookPaddleTests(BaseSuscripcionTests):
    def setUp(self):
        self.cliente = APIClient()

    def enviar(self, payload, *, firma=None, secreto=SECRETO):
        cuerpo, cabecera = firmar(payload, secreto)
        return self.cliente.post(
            "/api/suscripciones/webhooks/paddle/",
            data=cuerpo,
            content_type="application/json",
            HTTP_PADDLE_SIGNATURE=firma or cabecera,
        )

    def evento_suscripcion(self, estado="active", event_id="evt_sub_1"):
        return {
            "event_id": event_id,
            "event_type": "subscription.activated",
            "data": {
                "id": "sub_1",
                "customer_id": "ctm_1",
                "status": estado,
                "custom_data": {"organizacion_id": str(self.org.id)},
                "items": [{"price": {"id": "pri_mensual"}}],
                "current_billing_period": {
                    "starts_at": "2026-11-30T06:00:00Z",
                    "ends_at": "2026-12-30T06:00:00Z",
                },
            },
        }

    def evento_pago(self, event_id="evt_pago_1"):
        return {
            "event_id": event_id,
            "event_type": "transaction.completed",
            "data": {
                "id": "txn_1",
                "subscription_id": "sub_1",
                "customer_id": "ctm_1",
                "billing_period": {
                    "starts_at": "2026-11-30T06:00:00Z",
                    "ends_at": "2026-12-30T06:00:00Z",
                },
                "details": {
                    "totals": {
                        "subtotal": "9900",
                        "tax": "0",
                        "total": "9900",
                        "currency_code": "USD",
                    }
                },
            },
        }

    def test_activacion_por_webhook(self):
        respuesta = self.enviar(self.evento_suscripcion())
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)

        suscripcion = Suscripcion.objects.get(organizacion=self.org)
        self.assertEqual(suscripcion.estado, Suscripcion.Estado.ACTIVA)
        self.assertEqual(suscripcion.plan, self.plan)
        self.assertEqual(suscripcion.suscripcion_externa_id, "sub_1")
        self.assertEqual(suscripcion.cliente_externo_id, "ctm_1")
        self.assertEqual(suscripcion.periodo_fin, date(2026, 12, 30))
        self.org.refresh_from_db()
        self.assertEqual(self.org.limite_tokens_llm_mensual, 2_000_000)

    def test_webhook_duplicado_es_idempotente(self):
        self.enviar(self.evento_suscripcion())
        respuesta = self.enviar(self.evento_suscripcion())
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertTrue(respuesta.data["duplicado"])
        self.assertEqual(EventoPasarela.objects.count(), 1)

    def test_firma_invalida_se_rechaza(self):
        respuesta = self.enviar(self.evento_suscripcion(), firma="ts=1;h1=malo")
        self.assertEqual(respuesta.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(EventoPasarela.objects.count(), 0)

    def test_firma_con_otro_secreto_se_rechaza(self):
        respuesta = self.enviar(self.evento_suscripcion(), secreto="otro")
        self.assertEqual(respuesta.status_code, status.HTTP_403_FORBIDDEN)

    def test_pago_completado_crea_factura(self):
        self.enviar(self.evento_suscripcion())
        respuesta = self.enviar(self.evento_pago())
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        factura = FacturaSuscripcion.objects.get(externa_id="txn_1")
        self.assertEqual(factura.total, Decimal("99.00"))
        self.assertEqual(factura.estado, FacturaSuscripcion.Estado.PAGADA)

    def test_pago_fallido_marca_morosa(self):
        self.enviar(self.evento_suscripcion())
        payload = self.evento_pago("evt_fallo")
        payload["event_type"] = "transaction.payment_failed"
        payload["data"]["id"] = "txn_fallo"
        respuesta = self.enviar(payload)
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        suscripcion = Suscripcion.objects.get(organizacion=self.org)
        self.assertEqual(suscripcion.estado, Suscripcion.Estado.MOROSA)

    def test_cancelacion_mantiene_acceso_hasta_periodo(self):
        self.enviar(self.evento_suscripcion())
        payload = self.evento_suscripcion(event_id="evt_cancel")
        payload["event_type"] = "subscription.canceled"
        payload["data"]["status"] = "canceled"
        respuesta = self.enviar(payload)
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        suscripcion = Suscripcion.objects.get(organizacion=self.org)
        self.assertEqual(suscripcion.estado, Suscripcion.Estado.CANCELADA)
        self.assertTrue(suscripcion.cancelar_al_final)
        self.assertTrue(suscripcion.acceso_permitido)

    def test_evento_de_otra_suscripcion_no_pisa_el_estado(self):
        self.enviar(self.evento_suscripcion())
        payload = self.evento_suscripcion(event_id="evt_otra")
        payload["data"]["id"] = "sub_2"
        payload["data"]["items"] = [{"price": {"id": "pri_anual"}}]
        respuesta = self.enviar(payload)
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertTrue(respuesta.data["ignorado"])
        suscripcion = Suscripcion.objects.get(organizacion=self.org)
        self.assertEqual(suscripcion.suscripcion_externa_id, "sub_1")
        self.assertEqual(suscripcion.plan, self.plan)

    def test_permite_resuscribir_si_la_anterior_estaba_cancelada(self):
        self.enviar(self.evento_suscripcion())
        cancelado = self.evento_suscripcion(event_id="evt_cancel_2")
        cancelado["event_type"] = "subscription.canceled"
        cancelado["data"]["status"] = "canceled"
        self.enviar(cancelado)

        nueva = self.evento_suscripcion(event_id="evt_sub_2")
        nueva["data"]["id"] = "sub_2"
        respuesta = self.enviar(nueva)
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertFalse(respuesta.data["ignorado"])
        suscripcion = Suscripcion.objects.get(organizacion=self.org)
        self.assertEqual(suscripcion.suscripcion_externa_id, "sub_2")
        self.assertEqual(suscripcion.estado, Suscripcion.Estado.ACTIVA)


class ModulosPlanTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organizacion.objects.create(nombre="Clínica módulos")
        cls.sede = Sede.objects.create(organizacion=cls.org, nombre="Sede única")
        cls.admin = Usuario.objects.create_user(
            "admin_mod", password="x-Clave-2026!", rol="admin"
        )
        cls.admin.sedes.set([cls.sede])
        cls.plan = Plan.objects.create(
            codigo="plan_modulos",
            nombre="Plan módulos",
            precio_mensual=Decimal("10.00"),
            precio_anual=Decimal("100.00"),
            limite_sedes=1,
            limite_usuarios=1,
            limite_tokens_llm=1000,
            modulos=["pacientes"],
        )
        cls.suscripcion = Suscripcion.objects.get(organizacion=cls.org)

    def setUp(self):
        self.cliente = APIClient()
        self.cliente.force_login(self.admin)
        self.plan.modulos = ["pacientes"]
        self.plan.limite_sedes = 1
        self.plan.limite_usuarios = 1
        self.plan.save()
        self.suscripcion.plan = self.plan
        self.suscripcion.estado = Suscripcion.Estado.ACTIVA
        self.suscripcion.periodo_inicio = timezone.localdate()
        self.suscripcion.periodo_fin = timezone.localdate() + timedelta(days=30)
        self.suscripcion.save()

    def test_modulo_no_incluido_bloquea_api(self):
        respuesta = self.cliente.get("/api/pagos/")
        self.assertEqual(respuesta.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(respuesta.json()["codigo"], "modulo_no_incluido")
        permitido = self.cliente.get("/api/pacientes/")
        self.assertEqual(permitido.status_code, status.HTTP_200_OK)

    def test_limite_de_sedes_al_crear(self):
        respuesta = self.cliente.post(
            "/api/sedes/", {"nombre": "Sede nueva"}, format="json"
        )
        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("1 sede", respuesta.json()["detail"])

    def test_no_permite_reactivar_sede_si_el_plan_esta_lleno(self):
        inactiva = Sede.objects.create(
            organizacion=self.org, nombre="Sede inactiva", activa=False
        )
        respuesta = self.cliente.patch(
            f"/api/sedes/{inactiva.id}/", {"activa": True}, format="json"
        )
        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("1 sede", respuesta.json()["detail"])
        inactiva.refresh_from_db()
        self.assertFalse(inactiva.activa)

        self.sede.activa = False
        self.sede.save(update_fields=["activa"])
        respuesta = self.cliente.patch(
            f"/api/sedes/{inactiva.id}/", {"activa": True}, format="json"
        )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        inactiva.refresh_from_db()
        self.assertTrue(inactiva.activa)

    def test_no_permite_reactivar_usuario_si_el_plan_esta_lleno(self):
        inactivo = Usuario.objects.create_user(
            "inactivo_mod", password="x-Clave-2026!", rol="recepcionista"
        )
        inactivo.is_active = False
        inactivo.save(update_fields=["is_active"])
        inactivo.sedes.set([self.sede])
        respuesta = self.cliente.patch(
            f"/api/usuarios/{inactivo.id}/", {"is_active": True}, format="json"
        )
        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("1 usuario", respuesta.json()["detail"])
        inactivo.refresh_from_db()
        self.assertFalse(inactivo.is_active)

    def test_limite_de_usuarios_al_invitar(self):
        respuesta = self.cliente.post(
            "/api/invitaciones/",
            {
                "email": "nuevo@clinica.test",
                "rol": "recepcionista",
                "sedes": [self.sede.id],
            },
            format="json",
        )
        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("1 usuario", respuesta.json()["detail"])

    def test_acceso_devuelve_modulos_y_limites(self):
        respuesta = self.cliente.get("/api/suscripciones/acceso/")
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data["modulos"], ["pacientes"])
        self.assertEqual(respuesta.data["limites"]["sedes"], 1)
        self.assertEqual(respuesta.data["uso"]["sedes"], 1)
        self.assertFalse(respuesta.data["puede_agregar_sede"])

    def test_usuario_activo_sin_sede_cuenta_en_organizacion_unica(self):
        self.assertEqual(uso_usuarios(self.org), 1)
        Usuario.objects.create_user(
            "sin_sede", password="x-Clave-2026!", rol="admin"
        )
        self.assertEqual(uso_usuarios(self.org), 2)

    def test_suscripcion_vencida_bloquea_escritura(self):
        self.suscripcion.estado = Suscripcion.Estado.VENCIDA
        self.suscripcion.save()
        lectura = self.cliente.get("/api/pacientes/")
        self.assertEqual(lectura.status_code, status.HTTP_200_OK)
        escritura = self.cliente.post(
            "/api/pacientes/",
            {"nombres": "Ana", "apellidos": "López"},
            format="json",
        )
        self.assertEqual(escritura.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(escritura.json()["codigo"], "suscripcion_vencida")

    def test_superusuario_no_queda_limitado(self):
        superusuario = Usuario.objects.create_superuser(
            "soporte", password="x-Clave-2026!", email="soporte@luna.test"
        )
        self.cliente.force_login(superusuario)
        self.plan.modulos = []
        self.plan.save()
        respuesta = self.cliente.get("/api/pagos/")
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
