from datetime import date, time, timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from agenda.models import Atencion, JornadaExterna
from pacientes.models import Paciente
from sedes.models import LugarExterno, Organizacion, Sede
from servicios.models import TipoTrabajo
from users.models import Doctor

from . import herramientas
from .cifrado import cifrar
from .models import ConversacionWhatsApp, MensajeWhatsApp

ADMIN = "+50492781437"


@override_settings(ADMIN_WHATSAPP=ADMIN)
class HerramientasAdminTests(TestCase):
    def setUp(self):
        org = Organizacion.objects.create(nombre="Clínica")
        self.sede = Sede.objects.create(organizacion=org, nombre="ODEM")
        self.doctor = Doctor.objects.create(
            tipo=Doctor.Tipo.PROPIO, nombres="Ana", apellidos="Ruiz"
        )
        self.doctor.sedes.set([self.sede])
        self.lugar = LugarExterno.objects.create(nombre="Clínica Externa")
        self.tipo = TipoTrabajo.objects.create(
            nombre="Cirugía externa", ambito=TipoTrabajo.Ambito.EXTERNO
        )
        self.conversacion = ConversacionWhatsApp.objects.create(
            telefono=ADMIN, agente_activo=True
        )
        self.fecha = timezone.localdate() + timedelta(days=3)
        self.admin = herramientas.HerramientasAdmin(self.conversacion)

    def _mensaje(self, texto):
        return MensajeWhatsApp.objects.create(
            conversacion=self.conversacion,
            rol=MensajeWhatsApp.Rol.HUMANO,
            contenido_cifrado=cifrar(texto),
        )

    def test_lista_clinicas_doctores_y_trabajos_externos(self):
        clinicas = self.admin.listar_clinicas_externas({})
        self.assertEqual(clinicas[0]["nombre"], "Clínica Externa")
        doctores = self.admin.listar_doctores_admin({})
        self.assertEqual(doctores[0]["doctor"], "Ana Ruiz")
        trabajos = self.admin.consultar_tipos_trabajo_externos({})
        self.assertEqual(trabajos[0]["trabajo"], "Cirugía externa")

    def test_prepara_y_confirma_atencion_externa(self):
        self._mensaje("registra una cirugía externa")
        resultado = self.admin.preparar_atencion_externa({
            "doctor_id": self.doctor.pk,
            "lugar_id": self.lugar.pk,
            "tipo_trabajo_id": self.tipo.pk,
            "fecha": self.fecha.isoformat(),
            "hora_inicio": "09:00",
            "hora_fin": "10:00",
            "monto_cobrado": "1500",
        })
        self.assertIn("pendiente_confirmacion", resultado)
        self.assertFalse(JornadaExterna.objects.exists())

        self._mensaje("sí")
        confirmado = self.admin.confirmar_accion({})
        self.assertTrue(confirmado["confirmado"])
        jornada = JornadaExterna.objects.get()
        self.assertEqual(jornada.doctor, self.doctor)
        self.assertEqual(jornada.lugar, self.lugar)
        self.assertEqual(jornada.tipo_trabajo, self.tipo)
        self.assertEqual(jornada.monto_cobrado, 1500)

    def test_no_prepara_si_choca_con_cita_interna(self):
        paciente = Paciente.objects.create(
            nombres="Luis", apellidos="Pérez", direccion="X", sede_origen=self.sede
        )
        interno = TipoTrabajo.objects.create(nombre="Limpieza interna")
        Atencion.objects.create(
            sede=self.sede, doctor=self.doctor, paciente=paciente,
            tipo_trabajo=interno, fecha=self.fecha,
            hora_inicio=time(9), hora_fin=time(10),
        )
        with self.assertRaises(herramientas.ErrorHerramienta):
            self.admin.preparar_atencion_externa({
                "doctor_id": self.doctor.pk,
                "lugar_id": self.lugar.pk,
                "tipo_trabajo_id": self.tipo.pk,
                "fecha": self.fecha.isoformat(),
                "hora_inicio": "09:30",
                "hora_fin": "10:30",
            })

    def test_el_agente_de_pacientes_no_puede_usar_herramientas_admin(self):
        paciente = herramientas.Herramientas(self.conversacion)
        resultado = paciente.ejecutar("preparar_atencion_externa", {})
        self.assertIn("error", resultado)
