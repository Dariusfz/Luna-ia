from unittest.mock import patch

from django.test import TestCase

from sedes.models import Organizacion, Sede
from servicios.models import TipoTrabajo

from . import agente, herramientas
from .cifrado import cifrar
from .models import ConversacionWhatsApp, MensajeWhatsApp


class TratamientosWhatsAppTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organizacion.objects.create(nombre="Clínica tratamientos")
        cls.sede = Sede.objects.create(organizacion=cls.org, nombre="Sede tratamientos")
        TipoTrabajo.objects.create(
            nombre="Limpieza dental",
            precio=500,
            ambito=TipoTrabajo.Ambito.INTERNO,
        )
        TipoTrabajo.objects.create(
            nombre="Extracción dental",
            precio=800,
            ambito=TipoTrabajo.Ambito.INTERNO,
        )

    def setUp(self):
        self.conversacion = ConversacionWhatsApp.objects.create(
            telefono="+50499990000", sede=self.sede
        )

    def _mensaje_paciente(self, texto):
        return MensajeWhatsApp.objects.create(
            conversacion=self.conversacion,
            rol=MensajeWhatsApp.Rol.PACIENTE,
            tipo=MensajeWhatsApp.Tipo.TEXTO,
            contenido_cifrado=cifrar(texto),
        )

    def test_no_odontologico_responde_catalogo_sin_llm(self):
        self._mensaje_paciente("Quiero un tratamiento neurológico")
        with patch("api_agente.llm.chat") as chat:
            respuesta = agente.responder(self.conversacion)
        self.assertIn("solo atendemos tratamientos odontológicos", respuesta)
        self.assertIn("Limpieza dental", respuesta)
        self.assertIn("Extracción dental", respuesta)
        chat.assert_not_called()

    def test_herramienta_no_avisa_por_tema_no_odontologico(self):
        with patch(
            "api_agente.herramientas.notificaciones.notificar_tratamiento_no_disponible"
        ) as notificar:
            resultado = herramientas.Herramientas(
                self.conversacion
            ).solicitar_revision_administrador(
                {"motivo": "tratamiento neurológico"}
            )
        self.assertTrue(resultado["no_odontologico"])
        self.assertFalse(resultado["registrado"])
        self.assertIn("Limpieza dental", resultado["tratamientos_disponibles"])
        notificar.assert_not_called()

    def test_aviso_odontologico_se_envia_una_sola_vez(self):
        equipo = herramientas.Herramientas(self.conversacion)
        with patch(
            "api_agente.herramientas.notificaciones.notificar_tratamiento_no_disponible"
        ) as notificar:
            primero = equipo.solicitar_revision_administrador(
                {"motivo": "Ortodoncia"}
            )
            segundo = equipo.solicitar_revision_administrador(
                {"motivo": "ortodoncia"}
            )
        self.assertTrue(primero["registrado"])
        self.assertTrue(segundo["ya_avisado"])
        self.assertEqual(notificar.call_count, 1)
        self.assertIn("Limpieza dental", primero["tratamientos_disponibles"])

    def test_odontopediatria_si_es_odontologia(self):
        self.assertFalse(
            herramientas.es_tema_no_odontologico("Quiero odontopediatría")
        )
        self.assertTrue(
            herramientas.es_tema_no_odontologico("Necesito un neurólogo")
        )
