from decimal import Decimal
from unittest.mock import patch

import httpx
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from sedes.models import Organizacion, Sede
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

    def test_requiere_sesion(self):
        respuesta = APIClient().get("/api/agente/panel/consumo-ia/")
        self.assertEqual(respuesta.status_code, 403)
