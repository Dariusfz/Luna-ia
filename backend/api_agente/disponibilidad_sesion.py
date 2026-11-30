"""
Flujo de disponibilidad para tratamientos que solo realiza un doctor por sesión.

El agente no puede ofrecer horarios de un doctor contratado porque no tiene
agenda fija. En su lugar crea una ``SolicitudDisponibilidad``, avisa al
administrador por WhatsApp y espera su respuesta (texto o audio). El audio se
transcribe y los horarios se confirman antes de enviárselos al paciente.
"""

import json
import logging
import re
from datetime import datetime, timedelta

from django.utils import timezone
from django.utils.dateparse import parse_date, parse_time

from agenda.serializers import AtencionSerializer
from servicios.models import TipoTrabajo
from users.models import Doctor

from . import llm, notificaciones
from .cifrado import cifrar
from .models import ConversacionWhatsApp, MensajeWhatsApp, SolicitudDisponibilidad
from .seguridad import es_confirmacion_simple, es_negacion

logger = logging.getLogger(__name__)

DURACION_CITA_MINUTOS = 20
DIAS_SEMANA = [
    "lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo",
]
MESES = {
    1: "enero", 2: "febrero", 3: "marzo", 4: "abril", 5: "mayo", 6: "junio",
    7: "julio", 8: "agosto", 9: "septiembre", 10: "octubre", 11: "noviembre",
    12: "diciembre",
}

MAX_OPCIONES = 8


class DisponibilidadError(Exception):
    """Error controlado del flujo de disponibilidad; el texto se muestra al paciente."""


def doctores_sesion_para(sede, tipo):
    """Doctores contratados de la sede que pueden realizar el tipo de trabajo."""
    consulta = Doctor.objects.filter(
        activo=True, tipo=Doctor.Tipo.CONTRATADO, sedes=sede
    )
    requeridas = list(tipo.especialidades.values_list("pk", flat=True))
    if requeridas:
        consulta = consulta.filter(especialidades__in=requeridas)
    return consulta.distinct().order_by("nombres", "apellidos")


def doctores_internos_para(sede, tipo):
    """Doctores internos de la sede que pueden realizar el tipo de trabajo."""
    consulta = Doctor.objects.filter(activo=True, tipo=Doctor.Tipo.PROPIO, sedes=sede)
    requeridas = list(tipo.especialidades.values_list("pk", flat=True))
    if requeridas:
        consulta = consulta.filter(especialidades__in=requeridas)
    return consulta.distinct()


def _fecha_larga(fecha) -> str:
    return f"{DIAS_SEMANA[fecha.weekday()]} {fecha.strftime('%d/%m/%Y')}"


def _hora_texto(hora) -> str:
    return hora.strftime("%H:%M")


def _nombre_doctor(doctor) -> str:
    return f"{doctor.nombres} {doctor.apellidos}"


def _solicitud_activa(telefono: str, texto: str = "") -> SolicitudDisponibilidad | None:
    """Solicitud pendiente o por confirmar. Si el admin escribe #12, se usa esa."""
    activas = SolicitudDisponibilidad.objects.filter(
        estado__in=(
            SolicitudDisponibilidad.Estado.PENDIENTE,
            SolicitudDisponibilidad.Estado.CONFIRMANDO,
        )
    ).select_related("sede", "tipo_trabajo", "doctor", "paciente", "conversacion")
    referencia = re.search(r"#(\d+)", texto or "")
    if referencia:
        return activas.filter(pk=int(referencia.group(1))).first()
    # Si ya hay un admin identificado, se priorizan sus solicitudes.
    propias = activas.filter(admin_telefono=telefono).first()
    return propias or activas.order_by("-creada").first()


def hay_solicitud_activa(telefono: str) -> bool:
    return _solicitud_activa(telefono) is not None


def _enviar_paciente(conversacion, texto: str) -> None:
    from . import evolution

    wa_id = evolution.enviar_texto(conversacion.telefono, texto)
    MensajeWhatsApp.objects.create(
        conversacion=conversacion,
        rol=MensajeWhatsApp.Rol.AGENTE,
        tipo=MensajeWhatsApp.Tipo.TEXTO,
        wa_message_id=wa_id or None,
        contenido_cifrado=cifrar(texto),
    )


def _enviar_admin(telefono: str, texto: str) -> None:
    notificaciones.enviar_a(telefono, texto)


def _texto_solicitud(solicitud: SolicitudDisponibilidad) -> str:
    paciente = solicitud.paciente
    nombre = (
        f"{paciente.nombres} {paciente.apellidos}" if paciente else "Paciente sin registrar"
    )
    lineas = [
        f"Hay un paciente que quiere agendar una cita (solicitud #{solicitud.pk})",
        f"Paciente: {nombre}",
        f"Teléfono: {solicitud.conversacion.telefono}",
        f"Tratamiento: {solicitud.tipo_trabajo.nombre}",
        f"Sede: {solicitud.sede.nombre}",
        f"Doctor por sesión: {_nombre_doctor(solicitud.doctor)}",
    ]
    if solicitud.fecha_deseada:
        lineas.append(f"Fecha deseada: {_fecha_larga(solicitud.fecha_deseada)}")
    if solicitud.hora_deseada:
        lineas.append(f"Hora aproximada: {_hora_texto(solicitud.hora_deseada)}")
    lineas.extend([
        "",
        "Este tratamiento solo lo realiza un doctor por sesión, por eso necesitamos",
        "que confirmes los horarios disponibles. Responde por audio o texto, por ejemplo:",
        '"el martes 2 de diciembre a las 10 y a las 3 de la tarde".',
        f"Referencia: #{solicitud.pk}",
    ])
    return "\n".join(lineas)


def crear_solicitud(
    conversacion: ConversacionWhatsApp,
    doctor: Doctor,
    sede,
    tipo: TipoTrabajo,
    fecha_deseada=None,
    hora_deseada=None,
) -> SolicitudDisponibilidad:
    """Crea la solicitud y avisa a los administradores."""
    existing = SolicitudDisponibilidad.objects.filter(
        conversacion=conversacion,
        tipo_trabajo=tipo,
        sede=sede,
        estado__in=(
            SolicitudDisponibilidad.Estado.PENDIENTE,
            SolicitudDisponibilidad.Estado.CONFIRMANDO,
            SolicitudDisponibilidad.Estado.OFRECIDA,
        ),
    ).first()
    if existing:
        return existing

    solicitud = SolicitudDisponibilidad.objects.create(
        conversacion=conversacion,
        paciente=conversacion.paciente,
        sede=sede,
        tipo_trabajo=tipo,
        doctor=doctor,
        fecha_deseada=fecha_deseada,
        hora_deseada=hora_deseada,
    )
    conversacion.estado = ConversacionWhatsApp.Estado.ESPERANDO_DISPONIBILIDAD
    conversacion.save(update_fields=["estado", "ultima_actividad"])
    notificaciones._enviar(_texto_solicitud(solicitud))
    return solicitud


# ---- interpretación de la respuesta del administrador ---------------------

def _limpiar_json(texto: str) -> str:
    texto = (texto or "").strip()
    texto = re.sub(r"^```(?:json)?", "", texto, flags=re.IGNORECASE).strip()
    texto = re.sub(r"```$", "", texto).strip()
    encontrado = re.search(r"\{.*\}", texto, re.DOTALL)
    return encontrado.group(0) if encontrado else texto


def _parsear_con_llm(texto: str, solicitud: SolicitudDisponibilidad) -> list[dict]:
    hoy = timezone.localdate()
    candidatos = "\n".join(
        f"- {doctor.pk}: {_nombre_doctor(doctor)}"
        for doctor in doctores_sesion_para(solicitud.sede, solicitud.tipo_trabajo)
    )
    fecha_pedida = (
        _fecha_larga(solicitud.fecha_deseada) if solicitud.fecha_deseada else "no indicada"
    )
    prompt = f"""Extrae horarios de la respuesta del administrador de una clínica dental.

Hoy es {DIAS_SEMANA[hoy.weekday()]} {hoy.isoformat()} (America/Tegucigalpa).
Sede: {solicitud.sede.nombre}
Tratamiento: {solicitud.tipo_trabajo.nombre}
Doctores por sesión candidatos:
{candidatos or "- (ninguno)"}
Fecha que pidió el paciente: {fecha_pedida}

Texto del administrador:
\"\"\"{texto}\"\"\"

Devuelve SOLO un objeto JSON, sin explicaciones:
{{"opciones": [{{"doctor_id": 1, "fecha": "AAAA-MM-DD", "hora_inicio": "HH:MM", "hora_fin": "HH:MM"}}]}}

Reglas:
- No inventes fechas ni horas. Si no hay una fecha y una hora claras, devuelve {{"opciones": []}}.
- Si dice "el martes" sin fecha, calcula el próximo martes futuro (hoy cuenta si aún no pasó la hora).
- Si no menciona doctor, usa doctor_id null.
- Si no dice la hora de fin, usa null.
- Usa formato de 24 horas y fechas AAAA-MM-DD.
- Máximo {MAX_OPCIONES} opciones.
"""
    try:
        respuesta = llm.chat(
            [{"role": "system", "content": prompt}, {"role": "user", "content": texto}],
            [],
            session_id=f"ses_disp_admin_{solicitud.pk}",
            organizacion=solicitud.sede.organizacion,
            origen="admin",
            referencia=f"solicitud:{solicitud.pk}",
        )
    except llm.LLMError:
        logger.exception("El LLM no pudo interpretar los horarios de la solicitud %s", solicitud.pk)
        return []
    return _normalizar_opciones(_limpiar_json(respuesta.get("content", "")), solicitud)


def _parsear_simple(texto: str, solicitud: SolicitudDisponibilidad) -> list[dict]:
    """Respaldo sin LLM para respuestas con fecha y hora explícitas."""
    texto = texto or ""
    fechas = re.findall(
        r"(?<!\d)(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?)(?!\d)",
        texto,
    )
    patron_hora = re.compile(
        r"(?<!\d)(\d{1,2})(?::(\d{2}))?\s*"
        r"(am|pm|a\.?m\.?|p\.?m\.?|de la mañana|de la tarde|de la noche)?",
        flags=re.IGNORECASE,
    )
    horas = []
    for coincidencia in patron_hora.finditer(texto):
        valor, minutos, sufijo = coincidencia.groups()
        # Sin minutos ni am/pm, un número suelto no es una hora.
        if not minutos and not sufijo:
            continue
        horas.append((valor, minutos, sufijo))
    if not horas:
        return []

    fecha_base = solicitud.fecha_deseada
    if fechas:
        crudo = fechas[0]
        fecha_base = None
        for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m", "%d-%m"):
            try:
                fecha = datetime.strptime(crudo, formato).date()
            except ValueError:
                continue
            if formato in ("%d/%m", "%d-%m"):
                fecha = fecha.replace(year=timezone.localdate().year)
                if fecha < timezone.localdate():
                    fecha = fecha.replace(year=fecha.year + 1)
            fecha_base = fecha
            break
    if fecha_base is None:
        return []

    opciones = []
    for valor, minutos, sufijo in horas[:MAX_OPCIONES]:
        try:
            hora = int(valor)
            minuto = int(minutos or 0)
        except ValueError:
            continue
        if sufijo:
            bajo = sufijo.lower().replace(".", "")
            if ("pm" in bajo or "tarde" in bajo or "noche" in bajo) and hora < 12:
                hora += 12
            if ("am" in bajo or "mañana" in bajo) and hora == 12:
                hora = 0
        if not (0 <= hora <= 23 and 0 <= minuto <= 59):
            continue
        inicio = datetime.strptime(f"{hora:02d}:{minuto:02d}", "%H:%M").time()
        fin = (datetime.combine(fecha_base, inicio) + timedelta(minutes=DURACION_CITA_MINUTOS)).time()
        opciones.append({
            "doctor_id": solicitud.doctor_id,
            "fecha": fecha_base.isoformat(),
            "hora_inicio": inicio.strftime("%H:%M"),
            "hora_fin": fin.strftime("%H:%M"),
        })
    return opciones


def _normalizar_opciones(crudo, solicitud: SolicitudDisponibilidad) -> list[dict]:
    if isinstance(crudo, str):
        try:
            crudo = json.loads(crudo)
        except (TypeError, ValueError):
            return []
    if not isinstance(crudo, dict):
        return []
    candidatos = {
        doctor.pk: doctor for doctor in doctores_sesion_para(solicitud.sede, solicitud.tipo_trabajo)
    }
    hoy = timezone.localdate()
    opciones = []
    for item in (crudo.get("opciones") or [])[:MAX_OPCIONES]:
        if not isinstance(item, dict):
            continue
        fecha = parse_date(str(item.get("fecha") or ""))
        inicio = parse_time(str(item.get("hora_inicio") or ""))
        if fecha is None or inicio is None or fecha < hoy:
            continue
        fin = parse_time(str(item.get("hora_fin") or "")) or (
            datetime.combine(fecha, inicio) + timedelta(minutes=DURACION_CITA_MINUTOS)
        ).time()
        if fin <= inicio:
            fin = (datetime.combine(fecha, inicio) + timedelta(minutes=DURACION_CITA_MINUTOS)).time()
        doctor_id = item.get("doctor_id") or solicitud.doctor_id
        try:
            doctor_id = int(doctor_id)
        except (TypeError, ValueError):
            doctor_id = solicitud.doctor_id
        if doctor_id not in candidatos:
            continue
        opciones.append({
            "doctor_id": doctor_id,
            "fecha": fecha.isoformat(),
            "hora_inicio": inicio.strftime("%H:%M"),
            "hora_fin": fin.strftime("%H:%M"),
        })
    return opciones


def interpretar_horarios(texto: str, solicitud: SolicitudDisponibilidad) -> list[dict]:
    opciones = _parsear_con_llm(texto, solicitud)
    if not opciones:
        opciones = _parsear_simple(texto, solicitud)
    return opciones


def _texto_confirmacion(solicitud: SolicitudDisponibilidad, texto: str, audio: bool) -> str:
    cabecera = (
        f'Escuché: "{texto}"\n\n' if audio else f'Recibí: "{texto}"\n\n'
    )
    lineas = [
        cabecera + "Entendí estos horarios (hora de Honduras):",
    ]
    for indice, opcion in enumerate(solicitud.opciones, start=1):
        fecha = parse_date(opcion["fecha"])
        doctor = Doctor.objects.filter(pk=opcion["doctor_id"]).first()
        detalle = f"{indice}) {_fecha_larga(fecha)} a las {opcion['hora_inicio']}"
        if doctor and doctor.pk != solicitud.doctor_id:
            detalle += f" con {_nombre_doctor(doctor)}"
        lineas.append(detalle)
    lineas.extend([
        "",
        "¿Son correctos? Responda SÍ para enviarlos al paciente o envíe la corrección.",
        f"Referencia: #{solicitud.pk}",
    ])
    return "\n".join(lineas)


def _ofrecer_al_paciente(solicitud: SolicitudDisponibilidad) -> None:
    lineas = [
        f"La clínica confirmó estos horarios para {solicitud.tipo_trabajo.nombre} "
        f"en {solicitud.sede.nombre}:",
    ]
    for indice, opcion in enumerate(solicitud.opciones, start=1):
        fecha = parse_date(opcion["fecha"])
        doctor = Doctor.objects.filter(pk=opcion["doctor_id"]).first()
        detalle = f"{indice}) {_fecha_larga(fecha)} a las {opcion['hora_inicio']}"
        if doctor:
            detalle += f" con {_nombre_doctor(doctor)}"
        lineas.append(detalle)
    lineas.extend([
        "",
        "¿Cuál horario prefiere? Responda con el número de la opción.",
    ])
    _enviar_paciente(solicitud.conversacion, "\n".join(lineas))
    solicitud.estado = SolicitudDisponibilidad.Estado.OFRECIDA
    solicitud.save(update_fields=["estado", "actualizada"])
    conversacion = solicitud.conversacion
    conversacion.estado = ConversacionWhatsApp.Estado.ESPERANDO_HORARIO
    conversacion.save(update_fields=["estado", "ultima_actividad"])


def manejar_respuesta_admin(
    conversacion_admin: ConversacionWhatsApp,
    texto: str,
    fue_audio: bool = False,
) -> bool:
    """
    Procesa lo que respondió el administrador. Devuelve True si el mensaje
    pertenecía a una solicitud de disponibilidad y ya se respondió.
    """
    texto = (texto or "").strip()
    solicitud = _solicitud_activa(conversacion_admin.telefono, texto)
    if solicitud is None:
        return False

    # La referencia "#12" puede venir en la misma respuesta ("sí #12").
    texto_respuesta = re.sub(r"#\d+", "", texto).strip() or texto

    if not solicitud.admin_telefono:
        solicitud.admin_telefono = conversacion_admin.telefono

    if solicitud.estado == SolicitudDisponibilidad.Estado.OFRECIDA:
        _enviar_admin(
            conversacion_admin.telefono,
            f"La solicitud #{solicitud.pk} ya fue enviada al paciente. "
            "Esperamos su respuesta para confirmar la cita.",
        )
        return True

    if (
        solicitud.estado == SolicitudDisponibilidad.Estado.CONFIRMANDO
        and es_confirmacion_simple(texto_respuesta)
    ):
        solicitud.save(update_fields=["admin_telefono", "actualizada"])
        _ofrecer_al_paciente(solicitud)
        _enviar_admin(
            conversacion_admin.telefono,
            f"Listo. Envié los horarios de la solicitud #{solicitud.pk} al paciente "
            f"{solicitud.conversacion.telefono} y le pedí que elija uno.",
        )
        return True

    if (
        solicitud.estado == SolicitudDisponibilidad.Estado.CONFIRMANDO
        and es_negacion(texto_respuesta)
    ):
        solicitud.estado = SolicitudDisponibilidad.Estado.PENDIENTE
        solicitud.opciones = []
        solicitud.save(update_fields=["estado", "opciones", "actualizada"])
        _enviar_admin(
            conversacion_admin.telefono,
            "Entendido. Envíe de nuevo los horarios correctos por audio o texto.",
        )
        return True

    opciones = interpretar_horarios(texto, solicitud)
    if not opciones:
        _enviar_admin(
            conversacion_admin.telefono,
            "No pude identificar una fecha y hora en su respuesta.\n"
            "Envíe los horarios otra vez indicando día y hora, por ejemplo:\n"
            '"martes 2 de diciembre a las 10 y a las 3 de la tarde".\n'
            f"Referencia: #{solicitud.pk}",
        )
        return True

    solicitud.opciones = opciones
    solicitud.texto_admin = texto
    solicitud.estado = SolicitudDisponibilidad.Estado.CONFIRMANDO
    solicitud.save(
        update_fields=["opciones", "texto_admin", "estado", "admin_telefono", "actualizada"]
    )
    _enviar_admin(
        conversacion_admin.telefono,
        _texto_confirmacion(solicitud, texto, fue_audio),
    )
    return True


def opciones_activas(conversacion: ConversacionWhatsApp) -> SolicitudDisponibilidad | None:
    return (
        SolicitudDisponibilidad.objects.filter(
            conversacion=conversacion,
            estado=SolicitudDisponibilidad.Estado.OFRECIDA,
        )
        .select_related("sede", "tipo_trabajo", "doctor", "paciente")
        .order_by("-creada")
        .first()
    )


def crear_cita_desde_opcion(
    conversacion: ConversacionWhatsApp,
    opcion: int,
    request,
):
    """Crea la cita con la opción que eligió el paciente."""
    solicitud = opciones_activas(conversacion)
    if solicitud is None:
        raise DisponibilidadError(
            "No hay horarios pendientes por elegir. Consulta primero la disponibilidad."
        )
    try:
        indice = int(opcion)
    except (TypeError, ValueError):
        indice = 0
    if not 1 <= indice <= len(solicitud.opciones):
        raise DisponibilidadError(
            f"Elige una opción entre 1 y {len(solicitud.opciones)}."
        )
    datos_opcion = solicitud.opciones[indice - 1]
    doctor = Doctor.objects.filter(pk=datos_opcion["doctor_id"], activo=True).first()
    if doctor is None:
        raise DisponibilidadError("El doctor de esa opción ya no está disponible.")

    datos = {
        "sede": solicitud.sede_id,
        "doctor": doctor.pk,
        "paciente": conversacion.paciente_id or solicitud.paciente_id,
        "tipo_trabajo": solicitud.tipo_trabajo_id,
        "fecha": datos_opcion["fecha"],
        "hora_inicio": datos_opcion["hora_inicio"],
        "hora_fin": datos_opcion["hora_fin"],
        "honorario_doctor": "0",
    }
    from agenda.models import Atencion

    serializer = AtencionSerializer(
        data=datos,
        context={"request": request, "origen": Atencion.Origen.AGENTE_WHATSAPP},
    )
    if not serializer.is_valid():
        errores = "; ".join(
            f"{campo}: {' '.join(str(m) for m in mensajes)}"
            for campo, mensajes in serializer.errors.items()
        )
        raise DisponibilidadError(
            f"No se pudo agendar ese horario: {errores}. Elige otra opción."
        )
    cita = serializer.save()
    solicitud.estado = SolicitudDisponibilidad.Estado.ACEPTADA
    solicitud.atencion = cita
    solicitud.save(update_fields=["estado", "atencion", "actualizada"])
    conversacion.estado = ConversacionWhatsApp.Estado.INICIO
    conversacion.borrador = {}
    conversacion.save(update_fields=["estado", "borrador", "ultima_actividad"])
    return cita


def resumen_cita(cita) -> dict:
    return {
        "cita_creada": True,
        "fecha": cita.fecha.isoformat(),
        "hora": cita.hora_inicio.strftime("%H:%M"),
        "tratamiento": cita.tipo_trabajo.nombre,
        "sede": cita.sede.nombre,
        "doctor": _nombre_doctor(cita.doctor),
    }
