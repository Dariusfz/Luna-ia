from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from users.models import Usuario

from .cifrado import cifrar
from .models import ConfiguracionAgente, ConversacionWhatsApp, MensajeWhatsApp
from .tasks import procesar_texto

URL_ESTADO = "/api/agente/panel/estado/"
URL_RESUMEN = "/api/agente/panel/resumen/"
SECRETO = "secreto-de-prueba"
URL_WEBHOOK = f"/api/agente/webhook/evolution/{SECRETO}/"
TELEFONO = "+50499999999"
JID = "50499999999@s.whatsapp.net"


def apagar_agente():
    ConfiguracionAgente.objects.filter(pk=ConfiguracionAgente.PK).update(activo=False)


def evento_webhook(texto="Hola", wa_id="MSG1"):
    return {
        "event": "messages.upsert",
        "instance": "luna-ia",
        "data": {
            "key": {"remoteJid": JID, "fromMe": False, "id": wa_id},
            "messageType": "conversation",
            "message": {"conversation": texto},
            "pushName": "Ana",
        },
    }


class EstadoAgentePanelTests(TestCase):
    """Interruptor global del agente expuesto en el panel."""

    def setUp(self):
        self.admin = Usuario.objects.create_user(
            "admin", password="x-Clave-2026!", rol="admin"
        )
        self.recep = Usuario.objects.create_user(
            "recep", password="x-Clave-2026!", rol="recepcionista"
        )
        self.doctor = Usuario.objects.create_user(
            "doctor", password="x-Clave-2026!", rol="doctor"
        )
        self.api_admin = APIClient()
        self.api_admin.force_login(self.admin)
        self.api_recep = APIClient()
        self.api_recep.force_login(self.recep)
        self.api_doctor = APIClient()
        self.api_doctor.force_login(self.doctor)

    def test_por_defecto_el_agente_esta_encendido(self):
        datos = self.api_admin.get(URL_ESTADO).json()
        self.assertTrue(datos["activo"])

    def test_admin_apaga_y_queda_registrado_quien_lo_hizo(self):
        respuesta = self.api_admin.patch(
            URL_ESTADO,
            {"activo": False, "motivo": "Atención manual del día"},
            format="json",
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(respuesta.json()["activo"])
        self.assertEqual(respuesta.json()["motivo"], "Atención manual del día")
        fila = ConfiguracionAgente.obtener()
        self.assertFalse(fila.activo)
        self.assertEqual(fila.actualizado_por, self.admin)
        self.assertFalse(ConfiguracionAgente.esta_activo())

    def test_admin_vuelve_a_encender_el_agente(self):
        self.api_admin.patch(URL_ESTADO, {"activo": False}, format="json")
        respuesta = self.api_admin.patch(URL_ESTADO, {"activo": True}, format="json")
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(ConfiguracionAgente.esta_activo())

    def test_recepcion_puede_ver_pero_no_cambiar_el_interruptor(self):
        self.assertEqual(self.api_recep.get(URL_ESTADO).status_code, 200)
        respuesta = self.api_recep.patch(URL_ESTADO, {"activo": False}, format="json")
        self.assertEqual(respuesta.status_code, 403)
        self.assertTrue(ConfiguracionAgente.esta_activo())

    def test_doctor_no_accede(self):
        self.assertEqual(self.api_doctor.get(URL_ESTADO).status_code, 403)
        self.assertEqual(
            self.api_doctor.patch(URL_ESTADO, {"activo": False}, format="json").status_code,
            403,
        )

    def test_el_resumen_informa_si_el_agente_esta_apagado(self):
        apagar_agente()
        datos = self.api_admin.get(URL_RESUMEN).json()
        self.assertFalse(datos["agente_habilitado"])


@override_settings(EVOLUTION_WEBHOOK_SECRET=SECRETO, ADMIN_WHATSAPP="")
class WebhookConAgenteApagadoTests(TestCase):
    def setUp(self):
        self.api = APIClient()
        self.delay_texto = patch.object(procesar_texto, "delay").start()
        self.addCleanup(patch.stopall)

    def test_guarda_el_mensaje_pero_no_encola_respuesta(self):
        apagar_agente()
        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.api.post(URL_WEBHOOK, evento_webhook(), format="json")

        self.assertEqual(respuesta.status_code, 200)
        mensaje = MensajeWhatsApp.objects.get()
        self.assertEqual(mensaje.conversacion.telefono, TELEFONO)
        self.delay_texto.assert_not_called()

    @patch("api_agente.webhook.procesar_recordatorio.delay")
    @patch("api_agente.webhook.recordatorios.hay_recordatorio_activo", return_value=True)
    @patch("api_agente.webhook.recordatorios.detectar_respuesta", return_value="confirmar")
    def test_la_respuesta_a_un_recordatorio_sigue_atiendiendose(
        self, detectar, hay_recordatorio, delay_recordatorio
    ):
        # El flujo del recordatorio es determinista (no usa el LLM) y ya funciona
        # en hilos pausados; apagar el agente no debe perder confirmaciones.
        apagar_agente()
        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.api.post(URL_WEBHOOK, evento_webhook("1"), format="json")

        self.assertEqual(respuesta.status_code, 200)
        delay_recordatorio.assert_called_once()
        self.delay_texto.assert_not_called()


@override_settings(EVOLUTION_WEBHOOK_SECRET=SECRETO, ADMIN_WHATSAPP="")
class NumeroBorradoTests(TestCase):
    """Borrar un hilo pausado debe reiniciar el número como nuevo."""

    def setUp(self):
        self.api = APIClient()
        self.delay_texto = patch.object(procesar_texto, "delay").start()
        self.addCleanup(patch.stopall)

    def test_borrar_un_hilo_pausado_no_conserva_la_pausa(self):
        ConversacionWhatsApp.objects.create(telefono=TELEFONO, agente_activo=False).delete()

        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.api.post(
                URL_WEBHOOK, evento_webhook("Hola de nuevo"), format="json"
            )

        self.assertEqual(respuesta.status_code, 200)
        nueva = ConversacionWhatsApp.objects.get(telefono=TELEFONO)
        self.assertTrue(nueva.agente_activo)
        self.delay_texto.assert_called_once()


class TareasConAgenteApagadoTests(TestCase):
    def setUp(self):
        self.conversacion = ConversacionWhatsApp.objects.create(telefono=TELEFONO)
        self.mensaje = MensajeWhatsApp.objects.create(
            conversacion=self.conversacion,
            rol=MensajeWhatsApp.Rol.PACIENTE,
            contenido_cifrado=cifrar("Hola"),
        )
        apagar_agente()

    @patch("api_agente.tasks.evolution.enviar_texto")
    @patch("api_agente.tasks.agente.responder")
    def test_procesar_texto_no_llama_al_llm(self, responder, enviar):
        procesar_texto(self.mensaje.pk)
        responder.assert_not_called()
        enviar.assert_not_called()

    @patch("api_agente.tasks.evolution.descargar_audio")
    @patch("api_agente.tasks.agente.responder")
    def test_procesar_audio_no_descarga_ni_responde(self, responder, descargar):
        from .tasks import procesar_audio

        audio = MensajeWhatsApp.objects.create(
            conversacion=self.conversacion,
            rol=MensajeWhatsApp.Rol.PACIENTE,
            tipo=MensajeWhatsApp.Tipo.AUDIO,
            wa_message_id="wamid-audio",
            contenido_cifrado=cifrar("[audio]"),
        )
        procesar_audio(audio.pk)
        descargar.assert_not_called()
        responder.assert_not_called()
