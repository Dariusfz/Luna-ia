from datetime import date, timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from agenda.models import Atencion
from pacientes.models import Paciente
from sedes.models import Organizacion, Sede
from servicios.models import Especialidad, TipoTrabajo
from users.models import Doctor

from . import disponibilidad_sesion, herramientas, notificaciones
from .cifrado import cifrar, descifrar
from .models import ConversacionWhatsApp, MensajeWhatsApp, SolicitudDisponibilidad

ADMIN = "+50488888888"
TELEFONO = "+50499999999"


@override_settings(ADMIN_WHATSAPP=ADMIN, NOTIFICACIONES_WHATSAPP=True)
class DisponibilidadSesionTests(TestCase):
    def setUp(self):
        org = Organizacion.objects.create(nombre="Clínica")
        self.sede = Sede.objects.create(organizacion=org, nombre="San Pedro")
        self.especialidad = Especialidad.objects.create(nombre="Ortodoncia")
        self.doctor = Doctor.objects.create(
            tipo=Doctor.Tipo.CONTRATADO, nombres="Carla", apellidos="Sesión"
        )
        self.doctor.sedes.set([self.sede])
        self.doctor.especialidades.set([self.especialidad])
        self.tipo = TipoTrabajo.objects.create(nombre="Brackets", precio=1000)
        self.tipo.especialidades.set([self.especialidad])
        self.paciente = Paciente.objects.create(
            nombres="Ana", apellidos="López", telefono=TELEFONO,
            direccion="Col. Centro", sede_origen=self.sede,
            fecha_nacimiento=date(1990, 5, 10),
        )
        self.conversacion = ConversacionWhatsApp.objects.create(
            telefono=TELEFONO, paciente=self.paciente
        )
        self.admin = ConversacionWhatsApp.objects.create(
            telefono=ADMIN, agente_activo=False
        )
        self.fecha = timezone.localdate() + timedelta(days=7)

    def _opcion(self):
        inicio = "10:00"
        return {
            "doctor_id": self.doctor.pk,
            "fecha": self.fecha.isoformat(),
            "hora_inicio": inicio,
            "hora_fin": "10:20",
        }

    @patch("api_agente.notificaciones.evolution.enviar_texto", return_value=None)
    def test_consultar_disponibilidad_pide_solicitud_si_solo_hay_doctor_por_sesion(self, _):
        datos = herramientas.Herramientas(self.conversacion).consultar_disponibilidad({
            "sede_id": self.sede.pk,
            "fecha": self.fecha.isoformat(),
            "tipo_trabajo_id": self.tipo.pk,
        })
        self.assertTrue(datos["requiere_solicitud"])
        self.assertEqual(
            [item["doctor_id"] for item in datos["doctores_por_sesion"]],
            [self.doctor.pk],
        )

    @patch("api_agente.notificaciones.evolution.enviar_texto", return_value=None)
    def test_preparar_cita_sin_doctor_interno_crea_solicitud_y_avisa(self, enviar):
        MensajeWhatsApp.objects.create(
            conversacion=self.conversacion,
            rol=MensajeWhatsApp.Rol.PACIENTE,
            contenido_cifrado=cifrar("quiero brackets"),
        )
        resultado = herramientas.Herramientas(self.conversacion).preparar_cita({
            "sede_id": self.sede.pk,
            "tipo_trabajo_id": self.tipo.pk,
            "fecha": self.fecha.isoformat(),
            "hora_inicio": "10:00",
        })
        self.assertTrue(resultado["solicitud_disponibilidad_creada"])
        self.assertTrue(SolicitudDisponibilidad.objects.exists())
        enviar.assert_called_once()
        self.assertIn("quiere agendar", enviar.call_args.args[1])

    @patch("api_agente.notificaciones.evolution.enviar_texto", return_value=None)
    def test_solicitud_avisa_al_admin_y_cambia_el_estado(self, enviar):
        resultado = herramientas.Herramientas(
            self.conversacion
        ).solicitar_disponibilidad_doctor_sesion({
            "sede_id": self.sede.pk,
            "tipo_trabajo_id": self.tipo.pk,
            "fecha": self.fecha.isoformat(),
        })
        self.assertIn("solicitud", resultado)
        enviar.assert_called_once()
        self.assertIn("quiere agendar", enviar.call_args.args[1])
        self.conversacion.refresh_from_db()
        self.assertEqual(
            self.conversacion.estado,
            ConversacionWhatsApp.Estado.ESPERANDO_DISPONIBILIDAD,
        )

    @patch("api_agente.notificaciones.evolution.enviar_texto", return_value=None)
    @patch("api_agente.disponibilidad_sesion.interpretar_horarios")
    def test_audio_del_admin_se_confirma_antes_de_ofrecerlo(self, interpretar, _):
        self._crear_solicitud()
        solicitud = SolicitudDisponibilidad.objects.get()
        interpretar.return_value = [self._opcion()]

        atendido = disponibilidad_sesion.manejar_respuesta_admin(
            self.admin, "el martes a las diez", fue_audio=True
        )

        self.assertTrue(atendido)
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.estado, SolicitudDisponibilidad.Estado.CONFIRMANDO)
        self.assertEqual(len(solicitud.opciones), 1)
        # La respuesta al admin incluye la transcripción y los horarios interpretados.
        textos = [llamada.args[1] for llamada in _.call_args_list]
        self.assertTrue(any("Escuché" in texto for texto in textos))

    @patch("api_agente.notificaciones.evolution.enviar_texto", return_value=None)
    @patch("api_agente.evolution.enviar_texto", return_value="wamid-paciente")
    @patch("api_agente.disponibilidad_sesion.interpretar_horarios")
    def test_al_confirmar_el_admin_se_ofrecen_los_horarios_al_paciente(
        self, interpretar, enviar_paciente, enviar_admin
    ):
        self._crear_solicitud()
        solicitud = SolicitudDisponibilidad.objects.get()
        interpretar.return_value = [self._opcion()]
        disponibilidad_sesion.manejar_respuesta_admin(self.admin, "martes a las 10", True)

        atendido = disponibilidad_sesion.manejar_respuesta_admin(self.admin, "sí", False)

        self.assertTrue(atendido)
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.estado, SolicitudDisponibilidad.Estado.OFRECIDA)
        self.conversacion.refresh_from_db()
        self.assertEqual(
            self.conversacion.estado,
            ConversacionWhatsApp.Estado.ESPERANDO_HORARIO,
        )
        mensaje = self.conversacion.mensajes.filter(
            rol=MensajeWhatsApp.Rol.AGENTE
        ).last()
        self.assertIn("1)", descifrar(mensaje.contenido_cifrado))

    @patch("api_agente.notificaciones.evolution.enviar_texto", return_value=None)
    @patch("api_agente.evolution.enviar_texto", return_value="wamid-paciente")
    @patch("api_agente.notificaciones.notificar_cita_creada")
    @patch("api_agente.disponibilidad_sesion.interpretar_horarios")
    def test_el_paciente_elige_una_opcion_y_se_crea_la_cita(
        self, interpretar, notificar, enviar_paciente, enviar_admin
    ):
        self._crear_solicitud()
        solicitud = SolicitudDisponibilidad.objects.get()
        interpretar.return_value = [self._opcion()]
        disponibilidad_sesion.manejar_respuesta_admin(self.admin, "martes a las 10", True)
        disponibilidad_sesion.manejar_respuesta_admin(self.admin, "sí", False)

        resultado = herramientas.Herramientas(
            self.conversacion
        ).seleccionar_horario_sesion({"opcion": 1})

        self.assertTrue(resultado["cita_creada"])
        cita = Atencion.objects.get()
        self.assertEqual(cita.doctor, self.doctor)
        self.assertEqual(cita.fecha, self.fecha)
        self.assertEqual(cita.hora_inicio.strftime("%H:%M"), "10:00")
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.estado, SolicitudDisponibilidad.Estado.ACEPTADA)
        notificar.assert_called_once_with(cita)

    @override_settings(NOTIFICACIONES_WHATSAPP=False)
    def test_parseo_simple_extrae_fecha_y_varias_horas(self):
        solicitud = self._crear_solicitud()
        texto = f"{self.fecha.strftime('%d/%m/%Y')} a las 10:30 y a las 15:00"
        opciones = disponibilidad_sesion._parsear_simple(texto, solicitud)
        self.assertEqual(len(opciones), 2)
        self.assertEqual(opciones[0]["hora_inicio"], "10:30")
        self.assertEqual(opciones[1]["hora_inicio"], "15:00")

    def _crear_solicitud(self):
        return disponibilidad_sesion.crear_solicitud(
            self.conversacion,
            self.doctor,
            self.sede,
            self.tipo,
            fecha_deseada=self.fecha,
        )


@override_settings(ADMIN_WHATSAPP=ADMIN, NOTIFICACIONES_WHATSAPP=True)
class AdminWebhookTests(TestCase):
    SECRETO = "secreto-disp"
    URL = f"/api/agente/webhook/evolution/{SECRETO}/"

    def setUp(self):
        self.api = APIClient()
        org = Organizacion.objects.create(nombre="Clínica")
        self.sede = Sede.objects.create(organizacion=org, nombre="Centro")
        self.paciente = Paciente.objects.create(
            direccion="X", nombres="Ana", apellidos="López", telefono=TELEFONO,
            sede_origen=self.sede,
        )
        self.conversacion = ConversacionWhatsApp.objects.create(
            telefono=TELEFONO, paciente=self.paciente
        )
        self.doctor = Doctor.objects.create(
            tipo=Doctor.Tipo.CONTRATADO, nombres="Carla", apellidos="Sesión"
        )
        self.doctor.sedes.set([self.sede])
        self.tipo = TipoTrabajo.objects.create(nombre="Brackets")
        self.solicitud = SolicitudDisponibilidad.objects.create(
            conversacion=self.conversacion,
            paciente=self.paciente,
            sede=self.sede,
            tipo_trabajo=self.tipo,
            doctor=self.doctor,
        )

    def _evento(self, jid, wa_id):
        return {
            "event": "messages.upsert",
            "data": {
                "key": {"remoteJid": jid, "fromMe": False, "id": wa_id},
                "messageType": "conversation",
                "message": {"conversation": "martes a las 10"},
            },
        }

    @patch("api_agente.tasks.procesar_admin.delay")
    def test_el_admin_con_solicitud_activa_se_encola_como_admin(self, delay):
        with override_settings(EVOLUTION_WEBHOOK_SECRET=self.SECRETO):
            with self.captureOnCommitCallbacks(execute=True):
                respuesta = self.api.post(
                    self.URL,
                    self._evento("50488888888@s.whatsapp.net", "ADM-1"),
                    format="json",
                )
        self.assertEqual(respuesta.status_code, 200)
        delay.assert_called_once()
        mensaje = MensajeWhatsApp.objects.get(wa_message_id="ADM-1")
        self.assertEqual(mensaje.rol, MensajeWhatsApp.Rol.HUMANO)
        mensaje.conversacion.refresh_from_db()
        # El admin ya no pausa su hilo al escribir.
        self.assertTrue(mensaje.conversacion.agente_activo)
