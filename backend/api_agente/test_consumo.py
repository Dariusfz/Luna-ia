from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import httpx
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from sedes.models import Organizacion, Sede
from suscripciones.models import Suscripcion
from users.models import Usuario

from . import consumo, llm
from .models import ConsumoLLM


class ConsumoLLMTests(TestCase):
    def setUp(self):
        self.organizacion = Organizacion.objects.create(nombre="Clínica")

    def test_registra_tokens_y_costo_estimado(self):
        with override_settings(
            LLM_MODEL="modelo-prueba",
            LLM_COSTO_ENTRADA_POR_MILLON=1.0,
            LLM_COSTO_SALIDA_POR_MILLON=2.0,
        ):
            consumo.registrar_uso(
                {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500},
                [{"role": "user", "content": "hola"}],
                {"content": "respuesta"},
                origen=ConsumoLLM.Origen.AGENTE,
                organizacion=self.organizacion,
                referencia="conv:1",
            )
        registro = ConsumoLLM.objects.get()
        self.assertEqual(registro.tokens_entrada, 1000)
        self.assertEqual(registro.tokens_salida, 500)
        self.assertEqual(registro.tokens_total, 1500)
        self.assertEqual(registro.costo_estimado, Decimal("0.002000"))
        self.assertEqual(registro.origen, ConsumoLLM.Origen.AGENTE)

    def test_limite_mensual_bloquea(self):
        self.organizacion.limite_tokens_llm_mensual = 100
        self.organizacion.save(update_fields=["limite_tokens_llm_mensual"])
        ConsumoLLM.objects.create(
            organizacion=self.organizacion,
            tokens_entrada=60,
            tokens_salida=40,
            tokens_total=100,
        )
        with self.assertRaises(consumo.LimiteConsumoLLM):
            consumo.verificar_limite(self.organizacion)

    def _periodo_que_cruza_el_mes(self):
        """Periodo pagado que empezó antes del día 1 y sigue vigente."""
        inicio_mes = timezone.localtime().replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        inicio_periodo = (inicio_mes - timedelta(days=1)).date()
        suscripcion = Suscripcion.objects.get(organizacion=self.organizacion)
        suscripcion.estado = Suscripcion.Estado.ACTIVA
        suscripcion.periodo_inicio = inicio_periodo
        suscripcion.periodo_fin = inicio_periodo + timedelta(days=30)
        suscripcion.save(
            update_fields=["estado", "periodo_inicio", "periodo_fin"]
        )
        return inicio_mes, suscripcion

    def test_el_consumo_no_se_reinicia_al_cambiar_de_mes(self):
        inicio_mes, suscripcion = self._periodo_que_cruza_el_mes()
        registro = ConsumoLLM.objects.create(
            organizacion=self.organizacion,
            tokens_total=700,
        )
        # Consumo del mes anterior, pero dentro del periodo pagado.
        ConsumoLLM.objects.filter(pk=registro.pk).update(
            creado=inicio_mes - timedelta(hours=12)
        )

        inicio, fin = consumo.periodo_consumo(self.organizacion)
        self.assertEqual(inicio.date(), suscripcion.periodo_inicio)
        self.assertEqual(fin, suscripcion.periodo_fin)
        self.assertEqual(consumo.tokens_usados_periodo(self.organizacion), 700)

    def test_al_renovar_la_suscripcion_se_inicia_un_periodo_nuevo(self):
        inicio_mes, suscripcion = self._periodo_que_cruza_el_mes()
        registro = ConsumoLLM.objects.create(
            organizacion=self.organizacion,
            tokens_total=700,
        )
        ConsumoLLM.objects.filter(pk=registro.pk).update(
            creado=inicio_mes - timedelta(hours=12)
        )

        suscripcion.periodo_inicio = timezone.localdate()
        suscripcion.periodo_fin = timezone.localdate() + timedelta(days=30)
        suscripcion.save(update_fields=["periodo_inicio", "periodo_fin"])

        self.assertEqual(consumo.tokens_usados_periodo(self.organizacion), 0)

    def test_el_limite_de_un_periodo_anual_escala_los_meses(self):
        self.organizacion.limite_tokens_llm_mensual = 1000
        self.organizacion.save(update_fields=["limite_tokens_llm_mensual"])
        suscripcion = Suscripcion.objects.get(organizacion=self.organizacion)
        suscripcion.periodo_inicio = timezone.localdate() - timedelta(days=365)
        suscripcion.periodo_fin = timezone.localdate()
        suscripcion.save(update_fields=["periodo_inicio", "periodo_fin"])

        self.assertEqual(consumo.meses_del_periodo(self.organizacion), 12)
        self.assertEqual(consumo.limite_tokens_periodo(self.organizacion), 12000)

    def test_el_limite_de_un_periodo_mensual_no_se_escala(self):
        self.organizacion.limite_tokens_llm_mensual = 1000
        self.organizacion.save(update_fields=["limite_tokens_llm_mensual"])
        suscripcion = Suscripcion.objects.get(organizacion=self.organizacion)
        suscripcion.periodo_inicio = timezone.localdate() - timedelta(days=30)
        suscripcion.periodo_fin = timezone.localdate()
        suscripcion.save(update_fields=["periodo_inicio", "periodo_fin"])

        self.assertEqual(consumo.meses_del_periodo(self.organizacion), 1)
        self.assertEqual(consumo.limite_tokens_periodo(self.organizacion), 1000)

    def test_bloqueo_manual(self):
        self.organizacion.consumo_llm_bloqueado = True
        self.organizacion.save(update_fields=["consumo_llm_bloqueado"])
        with self.assertRaises(consumo.LimiteConsumoLLM):
            consumo.verificar_limite(self.organizacion)

    @patch("api_agente.llm.httpx.post")
    def test_llm_no_gasta_tokens_si_esta_bloqueado(self, post):
        self.organizacion.consumo_llm_bloqueado = True
        self.organizacion.save(update_fields=["consumo_llm_bloqueado"])
        with self.assertRaises(llm.LLMError):
            llm.chat(
                [{"role": "user", "content": "hola"}],
                [],
                organizacion=self.organizacion,
            )
        post.assert_not_called()

    @patch("api_agente.llm.httpx.post")
    def test_llamada_exitosa_registra_consumo(self, post):
        post.return_value = httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": "hola"}}],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 30,
                    "total_tokens": 150,
                },
            },
        )
        llm.chat(
            [{"role": "user", "content": "hola"}],
            [],
            organizacion=self.organizacion,
            origen="agente",
            referencia="conv:7",
        )
        registro = ConsumoLLM.objects.get()
        self.assertEqual(registro.organizacion, self.organizacion)
        self.assertEqual(registro.tokens_total, 150)
        self.assertEqual(registro.referencia, "conv:7")


class ConsumoIAViewTests(TestCase):
    def setUp(self):
        self.organizacion = Organizacion.objects.create(
            nombre="Clínica", limite_tokens_llm_mensual=1000
        )
        self.sede = Sede.objects.create(
            organizacion=self.organizacion, nombre="Centro"
        )
        self.usuario = Usuario.objects.create_user(
            "admin_consumo", password="x-Clave-2026!", rol="admin"
        )
        self.usuario.sedes.set([self.sede])
        self.api = APIClient()
        self.api.force_login(self.usuario)
        ConsumoLLM.objects.create(
            organizacion=self.organizacion,
            origen=ConsumoLLM.Origen.AGENTE,
            tokens_entrada=500,
            tokens_salida=100,
            tokens_total=600,
        )
        ConsumoLLM.objects.create(
            organizacion=self.organizacion,
            origen=ConsumoLLM.Origen.ASISTENTE,
            tokens_entrada=150,
            tokens_salida=50,
            tokens_total=200,
        )

    def test_devuelve_total_y_desglose_por_origen(self):
        respuesta = self.api.get("/api/agente/panel/consumo-ia/")
        self.assertEqual(respuesta.status_code, 200)
        datos = respuesta.json()
        self.assertEqual(datos["limite_tokens"], 1000)
        self.assertEqual(datos["tokens_usados"], 800)
        self.assertEqual(datos["tokens_restantes"], 200)
        self.assertEqual(datos["porcentaje_usado"], 80.0)
        self.assertEqual(datos["estado"], "naranja")
        origenes = {item["clave"]: item for item in datos["origenes"]}
        self.assertEqual(origenes["agente"]["tokens"], 600)
        self.assertEqual(origenes["asistente"]["tokens"], 200)
        self.assertEqual(origenes["agente"]["porcentaje"], 60.0)
        self.assertEqual(origenes["asistente"]["porcentaje"], 20.0)

    def test_rojo_al_llegar_al_90_por_ciento(self):
        self.organizacion.limite_tokens_llm_mensual = 800
        self.organizacion.save(update_fields=["limite_tokens_llm_mensual"])
        datos = self.api.get("/api/agente/panel/consumo-ia/").json()
        self.assertEqual(datos["estado"], "rojo")

    def test_bloqueo_manual_se_refleja_en_el_estado(self):
        self.organizacion.consumo_llm_bloqueado = True
        self.organizacion.save(update_fields=["consumo_llm_bloqueado"])
        datos = self.api.get("/api/agente/panel/consumo-ia/").json()
        self.assertTrue(datos["bloqueado"])
        self.assertEqual(datos["estado"], "rojo")

    def test_expone_el_periodo_de_la_suscripcion_no_el_mes_calendario(self):
        inicio_mes = timezone.localtime().replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        inicio_periodo = (inicio_mes - timedelta(days=1)).date()
        fin_periodo = inicio_periodo + timedelta(days=30)
        suscripcion = Suscripcion.objects.get(organizacion=self.organizacion)
        suscripcion.estado = Suscripcion.Estado.ACTIVA
        suscripcion.periodo_inicio = inicio_periodo
        suscripcion.periodo_fin = fin_periodo
        suscripcion.save(
            update_fields=["estado", "periodo_inicio", "periodo_fin"]
        )

        datos = self.api.get("/api/agente/panel/consumo-ia/").json()

        self.assertTrue(datos["periodo_inicio"].startswith(inicio_periodo.isoformat()))
        self.assertEqual(datos["periodo_fin"], fin_periodo.isoformat())
        # Los 800 tokens siguen contando aunque el periodo empezó el mes pasado.
        self.assertEqual(datos["tokens_usados"], 800)

    def test_sin_suscripcion_usa_el_mes_calendario(self):
        self.organizacion.suscripcion.delete()
        datos = self.api.get("/api/agente/panel/consumo-ia/").json()
        inicio_mes = timezone.localtime().replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        self.assertTrue(datos["periodo_inicio"].startswith(inicio_mes.date().isoformat()))
        self.assertIsNone(datos["periodo_fin"])

    def test_requiere_sesion(self):
        respuesta = APIClient().get("/api/agente/panel/consumo-ia/")
        self.assertEqual(respuesta.status_code, 403)
