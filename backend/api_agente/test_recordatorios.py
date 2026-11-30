from datetime import date, timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from agenda.models import Atencion
from pacientes.models import Paciente
from sedes.models import Organizacion, Sede
from servicios.models import TipoTrabajo
from users.models import Doctor, Usuario

from . import recordatorios, webhook
from .cifrado import cifrar
from .models import ConversacionWhatsApp, MensajeWhatsApp, RecordatorioCita, TokenServicio

TELEFONO = "+50499999999"
TELEFONO_PACIENTE = "+504 9999-9999"
SECRETO = "secreto-recordatorios"
URL_WEBHOOK = f"/api/agente/webhook/evolution/{SECRETO}/"


@override_settings(
    RECORDATORIOS_WHATSAPP=True,
    NOTIFICACIONES_WHATSAPP=False,
    EVOLUTION_WEBHOOK_SECRET=SECRETO,
    ADMIN_WHATSAPP="",
)
class RecordatoriosBase(TestCase):
    def setUp(self):
        self.org = Organizacion.objects.create(nombre="Clínica")
        self.sede = Sede.objects.create(
            nombre="Sede ODEM", organizacion=self.org, direccion="Centro"
        )
        self.doctor = Doctor.objects.create(
            tipo="contratado", nombres="Luis", apellidos="Mejía"
        )
        self.doctor.sedes.set([self.sede])
        self.tipo = TipoTrabajo.objects.create(nombre="Limpieza", precio=500)
        self.paciente = Paciente.objects.create(
            nombres="Ana",
            apellidos="López",
            telefono=TELEFONO_PACIENTE,
            direccion="Col. Kennedy",
            sede_origen=self.sede,
            fecha_nacimiento=date(1990, 5, 10),
        )
        self.manana = timezone.localdate() + timedelta(days=1)
        self.cita = Atencion.objects.create(
            sede=self.sede,
            doctor=self.doctor,
            paciente=self.paciente,
            tipo_trabajo=self.tipo,
            fecha=self.manana,
            hora_inicio="10:00",
            hora_fin="10:20",
            precio_paciente=500,
        )
        self.conversacion = ConversacionWhatsApp.objects.create(telefono=TELEFONO)

    def crear_enviado(self, **campos):
        datos = {
            "atencion": self.cita,
            "fecha_cita": self.manana,
            "telefono": TELEFONO,
            "estado": RecordatorioCita.Estado.ENVIADO,
            "enviado": timezone.now(),
            "mensaje": recordatorios.texto_recordatorio(self.cita),
        }
        datos.update(campos)
        return RecordatorioCita.objects.create(**datos)

    def mensaje_paciente(self, texto):
        return MensajeWhatsApp.objects.create(
            conversacion=self.conversacion,
            rol=MensajeWhatsApp.Rol.PACIENTE,
            contenido_cifrado=cifrar(texto),
        )


class EnvioRecordatoriosTests(RecordatoriosBase):
    @patch("api_agente.evolution.enviar_texto", return_value="WA-REC-1")
    def test_envia_una_vez_y_registra_el_eco_del_mensaje(self, enviar):
        resultado = recordatorios.enviar_recordatorios(self.manana)

        self.assertEqual(resultado["total"], 1)
        self.assertEqual(resultado["enviados"], 1)
        enviar.assert_called_once()
        recordatorio = RecordatorioCita.objects.get(atencion=self.cita)
        self.assertEqual(recordatorio.estado, RecordatorioCita.Estado.ENVIADO)
        self.assertEqual(recordatorio.wa_message_id, "WA-REC-1")
        self.assertIn("Responda con una opción", recordatorio.mensaje)
        self.assertTrue(
            MensajeWhatsApp.objects.filter(wa_message_id="WA-REC-1").exists()
        )

        # Segunda ejecución de n8n: no vuelve a enviar.
        resultado = recordatorios.enviar_recordatorios(self.manana)
        self.assertEqual(resultado["enviados"], 0)
        self.assertEqual(resultado["omitidos"], 1)
        enviar.assert_called_once()

    @patch("api_agente.evolution.enviar_texto", return_value="WA-REC-1")
    def test_no_incluye_citas_canceladas_ni_pacientes_sin_telefono(self, enviar):
        self.cita.estado = Atencion.Estado.CANCELADA
        self.cita.save(update_fields=["estado"])
        self.assertEqual(recordatorios.enviar_recordatorios(self.manana)["total"], 0)

        self.cita.estado = Atencion.Estado.PENDIENTE
        self.cita.save(update_fields=["estado"])
        self.paciente.telefono = ""
        self.paciente.save(update_fields=["telefono"])
        resultado = recordatorios.enviar_recordatorios(self.manana)
        self.assertEqual(resultado["sin_telefono"], 1)
        enviar.assert_not_called()

    @patch("api_agente.evolution.enviar_texto", return_value="WA-UNO")
    def test_envio_individual_solo_manda_la_cita_elegida(self, enviar):
        otro = Paciente.objects.create(
            nombres="Otro", apellidos="Paciente", telefono="+504 8888-8888",
            direccion="X", sede_origen=self.sede,
        )
        otra_cita = Atencion.objects.create(
            sede=self.sede, doctor=self.doctor, paciente=otro, tipo_trabajo=self.tipo,
            fecha=self.manana, hora_inicio="11:00", hora_fin="11:20",
        )

        resultado = recordatorios.enviar_recordatorio_individual(
            self.cita.pk, self.manana
        )

        self.assertEqual(resultado["estado"], "enviado")
        self.assertEqual(resultado["atencion_id"], self.cita.pk)
        self.assertEqual(enviar.call_count, 1)
        self.assertFalse(
            RecordatorioCita.objects.filter(atencion=otra_cita).exists()
        )

    @patch("api_agente.evolution.enviar_texto", return_value="WA-UNO")
    def test_individual_no_reenvia_sin_forzar_y_si_lo_permite_con_forzar(self, enviar):
        self.crear_enviado()

        resultado = recordatorios.enviar_recordatorio_individual(
            self.cita.pk, self.manana
        )
        self.assertEqual(resultado["estado"], "enviado")
        self.assertEqual(resultado["motivo"], "Ya se envió")
        enviar.assert_not_called()

        resultado = recordatorios.enviar_recordatorio_individual(
            self.cita.pk, self.manana, forzar=True
        )
        self.assertEqual(resultado["estado"], "enviado")
        enviar.assert_called_once()

    @patch("api_agente.evolution.enviar_texto")
    def test_individual_no_reenvia_una_cita_ya_respondida(self, enviar):
        self.crear_enviado(
            estado=RecordatorioCita.Estado.CONFIRMADO,
            respuesta="1",
            respondido=timezone.now(),
            respuesta_enviada=True,
        )

        resultado = recordatorios.enviar_recordatorio_individual(
            self.cita.pk, self.manana, forzar=True
        )

        self.assertEqual(resultado["estado"], "confirmado")
        self.assertEqual(resultado["motivo"], "El paciente ya respondió")
        enviar.assert_not_called()

    @patch("api_agente.evolution.enviar_texto", side_effect=RuntimeError("sin red"))
    def test_un_fallo_queda_en_error_y_se_puede_reintentar(self, enviar):
        resultado = recordatorios.enviar_recordatorios(self.manana)
        self.assertEqual(resultado["errores"], 1)
        recordatorio = RecordatorioCita.objects.get(atencion=self.cita)
        self.assertEqual(recordatorio.estado, RecordatorioCita.Estado.ERROR)
        self.assertIn("sin red", recordatorio.ultimo_error)

        enviar.side_effect = None
        enviar.return_value = "WA-REC-2"
        resultado = recordatorios.enviar_recordatorios(self.manana)
        self.assertEqual(resultado["enviados"], 1)
        recordatorio.refresh_from_db()
        self.assertEqual(recordatorio.estado, RecordatorioCita.Estado.ENVIADO)


class InterpretacionRespuestaTests(TestCase):
    def test_reconoce_opciones_numeradas_botones_y_frases(self):
        casos = {
            "1": "confirmar",
            "1. Sí, asistiré": "confirmar",
            "2": "no_asistira",
            "3": "reprogramar",
            "confirmar:15": "confirmar",
            "no_asistira:15": "no_asistira",
            "Sí, asistiré": "confirmar",
            "si": "confirmar",
            "no podré": "no_asistira",
            "No podré asistir": "no_asistira",
            "quiero cambiar la fecha": "reprogramar",
            "tengo una pregunta sobre mi cita": None,
            "gracias": None,
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(recordatorios.detectar_respuesta(texto), esperado)


class RespuestaRecordatorioTests(RecordatoriosBase):
    @patch("api_agente.evolution.enviar_texto", return_value="WA-RESP-1")
    def test_confirmar_marca_la_cita_y_responde(self, enviar):
        self.crear_enviado()
        self.mensaje_paciente("1")

        atendido = recordatorios.procesar_respuesta(self.conversacion, "1")

        self.assertTrue(atendido)
        self.cita.refresh_from_db()
        self.assertEqual(self.cita.estado, Atencion.Estado.CONFIRMADA)
        recordatorio = RecordatorioCita.objects.get(atencion=self.cita)
        self.assertEqual(recordatorio.estado, RecordatorioCita.Estado.CONFIRMADO)
        self.assertTrue(recordatorio.respuesta_enviada)
        texto = enviar.call_args.args[1]
        self.assertIn("quedó confirmada", texto)

    @patch("api_agente.recordatorios.notificaciones.enviar_a_administradores")
    @patch("api_agente.evolution.enviar_texto", return_value="WA-RESP-2")
    def test_no_podra_avisar_al_admin_sin_cancelar_la_cita(self, enviar, avisar):
        self.crear_enviado()

        self.assertTrue(recordatorios.procesar_respuesta(self.conversacion, "no podré"))

        self.cita.refresh_from_db()
        self.assertEqual(self.cita.estado, Atencion.Estado.PENDIENTE)
        recordatorio = RecordatorioCita.objects.get(atencion=self.cita)
        self.assertEqual(recordatorio.estado, RecordatorioCita.Estado.NO_ASISTIRA)
        avisar.assert_called_once()
        self.assertIn("NO asistirá", avisar.call_args.args[0])
        self.assertIn("responda 3", enviar.call_args.args[1])

    @patch("api_agente.recordatorios.notificaciones.enviar_a_administradores")
    @patch("api_agente.evolution.enviar_texto", return_value="WA-RESP-3")
    def test_quiere_reprogramar_pide_fecha(self, enviar, avisar):
        self.crear_enviado()

        self.assertTrue(recordatorios.procesar_respuesta(self.conversacion, "3"))

        recordatorio = RecordatorioCita.objects.get(atencion=self.cita)
        self.assertEqual(recordatorio.estado, RecordatorioCita.Estado.REPROGRAMAR)
        avisar.assert_called_once()
        self.assertIn("qué día y hora", enviar.call_args.args[1])

    @patch("api_agente.recordatorios.notificaciones.enviar_a_administradores")
    @patch("api_agente.evolution.enviar_texto", return_value="WA-RESP-5")
    def test_despues_de_no_podre_el_3_permite_reprogramar(self, enviar, avisar):
        self.crear_enviado(
            estado=RecordatorioCita.Estado.NO_ASISTIRA,
            respuesta="no podré",
            respondido=timezone.now(),
            respuesta_enviada=True,
        )

        self.assertTrue(recordatorios.procesar_respuesta(self.conversacion, "3"))

        recordatorio = RecordatorioCita.objects.get(atencion=self.cita)
        self.assertEqual(recordatorio.estado, RecordatorioCita.Estado.REPROGRAMAR)
        self.assertIn("qué día y hora", enviar.call_args.args[1])

    @patch("api_agente.evolution.enviar_texto")
    def test_sin_recordatorio_activo_no_intercepta(self, enviar):
        self.assertFalse(recordatorios.procesar_respuesta(self.conversacion, "1"))
        enviar.assert_not_called()

    @patch("api_agente.evolution.enviar_texto", return_value="WA-RESP-4")
    def test_respuesta_repetida_no_vuelve_al_llm(self, enviar):
        self.crear_enviado(
            estado=RecordatorioCita.Estado.CONFIRMADO,
            respuesta_enviada=True,
            respondido=timezone.now(),
        )
        self.assertTrue(recordatorios.procesar_respuesta(self.conversacion, "sí"))
        self.assertIn("Ya tenemos registrada", enviar.call_args.args[1])

    def test_resumen_admin_incluye_conteos_y_detalle(self):
        texto = recordatorios.texto_resumen_admin(self.manana)
        self.assertIn("Resumen de citas para", texto)
        self.assertIn("Total: 1 citas", texto)
        self.assertIn("Confirmadas: 0", texto)
        self.assertIn("Por confirmar: 1", texto)
        self.assertIn("Sede ODEM", texto)
        self.assertIn("Ana López", texto)
        self.assertIn("Limpieza", texto)
        self.assertIn("10:00", texto)
        self.assertIn("L 500.00", texto)


class WebhookRecordatoriosTests(RecordatoriosBase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.delay = patch.object(webhook.procesar_recordatorio, "delay").start()
        self.addCleanup(patch.stopall)

    def evento(self, texto="1", **extra):
        datos = {
            "event": "messages.upsert",
            "instance": "luna-ia",
            "data": {
                "key": {
                    "remoteJid": "50499999999@s.whatsapp.net",
                    "fromMe": False,
                    "id": "MSG-REC-1",
                },
                "messageType": "conversation",
                "message": {"conversation": texto},
            },
        }
        for clave, valor in extra.items():
            datos["data"][clave] = valor
        return datos

    def test_respuesta_de_recordatorio_en_hilo_pausado_se_procesa(self):
        self.crear_enviado()
        self.conversacion.agente_activo = False
        self.conversacion.save(update_fields=["agente_activo"])

        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.api.post(URL_WEBHOOK, self.evento("1"), format="json")

        self.assertEqual(respuesta.status_code, 200)
        self.delay.assert_called_once()
        self.conversacion.refresh_from_db()
        self.assertFalse(self.conversacion.agente_activo)
        self.assertTrue(
            MensajeWhatsApp.objects.filter(wa_message_id="MSG-REC-1").exists()
        )

    def test_boton_del_recordatorio_se_interpreta_por_su_id(self):
        recordatorio = self.crear_enviado()
        datos = self.evento("")
        datos["data"]["messageType"] = "buttonsResponseMessage"
        datos["data"]["message"] = {
            "buttonsResponseMessage": {
                "selectedButtonId": f"confirmar:{recordatorio.pk}",
                "selectedDisplayText": "Sí, asistiré",
            }
        }

        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.api.post(URL_WEBHOOK, datos, format="json")

        self.assertEqual(respuesta.status_code, 200)
        self.delay.assert_called_once()

    def test_el_eco_del_recordatorio_no_pausa_el_hilo(self):
        texto = recordatorios.texto_recordatorio(self.cita)
        datos = self.evento(texto)
        datos["data"]["key"]["fromMe"] = True

        respuesta = self.api.post(URL_WEBHOOK, datos, format="json")

        self.assertEqual(respuesta.status_code, 200)
        self.conversacion.refresh_from_db()
        self.assertTrue(self.conversacion.agente_activo)


@override_settings(
    RECORDATORIOS_WHATSAPP=True,
    NOTIFICACIONES_WHATSAPP=False,
)
class EndpointsRecordatoriosTests(RecordatoriosBase):
    def setUp(self):
        super().setUp()
        self.token = TokenServicio.crear("n8n")
        self.api = APIClient()
        self.api.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token}")

    @patch("api_agente.evolution.enviar_texto", return_value="WA-API-1")
    def test_n8n_consulta_y_envia_con_token(self, enviar):
        respuesta = self.api.get(
            f"/api/agente/recordatorios/pendientes/?fecha={self.manana.isoformat()}"
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.data["total"], 1)

        respuesta = self.api.post(
            "/api/agente/recordatorios/enviar/",
            {"fecha": self.manana.isoformat()},
            format="json",
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.data["enviados"], 1)
        enviar.assert_called_once()

    def test_sin_token_no_se_puede_usar(self):
        api = APIClient()
        respuesta = api.get("/api/agente/recordatorios/pendientes/")
        self.assertIn(respuesta.status_code, (401, 403))

    def test_panel_lista_y_solo_admin_envia(self):
        admin = Usuario.objects.create_user("admin", password="x-Clave-2026!", rol="admin")
        recep = Usuario.objects.create_user(
            "recep", password="x-Clave-2026!", rol="recepcionista"
        )
        recep.sedes.set([self.sede])

        api_admin = APIClient()
        api_admin.force_login(admin)
        respuesta = api_admin.get(
            f"/api/agente/panel/recordatorios/?fecha={self.manana.isoformat()}"
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.data["total"], 1)

        api_recep = APIClient()
        api_recep.force_login(recep)
        respuesta = api_recep.post(
            "/api/agente/panel/recordatorios/enviar/",
            {"fecha": self.manana.isoformat()},
            format="json",
        )
        self.assertEqual(respuesta.status_code, 403)

    @patch("api_agente.evolution.enviar_texto", return_value="WA-API-2")
    def test_admin_envia_un_recordatorio_individual(self, enviar):
        admin = Usuario.objects.create_user("admin2", password="x-Clave-2026!", rol="admin")
        recep = Usuario.objects.create_user(
            "recep2", password="x-Clave-2026!", rol="recepcionista"
        )
        recep.sedes.set([self.sede])
        url = f"/api/agente/panel/recordatorios/{self.cita.pk}/enviar/"

        api_admin = APIClient()
        api_admin.force_login(admin)
        respuesta = api_admin.post(
            url, {"fecha": self.manana.isoformat()}, format="json"
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.data["estado"], "enviado")
        enviar.assert_called_once()

        api_recep = APIClient()
        api_recep.force_login(recep)
        respuesta = api_recep.post(
            url, {"fecha": self.manana.isoformat()}, format="json"
        )
        self.assertEqual(respuesta.status_code, 403)

    def test_individual_devuelve_404_si_la_cita_no_es_de_esa_fecha(self):
        admin = Usuario.objects.create_user("admin3", password="x-Clave-2026!", rol="admin")
        api_admin = APIClient()
        api_admin.force_login(admin)
        respuesta = api_admin.post(
            f"/api/agente/panel/recordatorios/{self.cita.pk}/enviar/",
            {"fecha": (self.manana + timedelta(days=5)).isoformat()},
            format="json",
        )
        self.assertEqual(respuesta.status_code, 404)
