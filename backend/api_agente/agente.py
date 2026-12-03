"""
Bucle del agente: historial de la conversación -> LLM -> herramientas -> respuesta.
"""

import json
import logging
import re

from django.utils import timezone
from .seguridad import (
    RESPUESTA_BLOQUEADA, RESPUESTA_MANIPULACION, RESPUESTA_MEDICA,
    detectar_emergencia, es_confirmacion_simple, es_consulta_medica,
    es_manipulacion, es_negacion, mensaje_emergencia, revisar_salida,
)
from sedes.models import Sede
from servicios.models import TipoTrabajo

from . import llm, notificaciones
from .cifrado import descifrar
from .contexto import bloque_ejemplos
from .herramientas import (
    DEFINICIONES,
    DEFINICIONES_ADMIN,
    Herramientas,
    HerramientasAdmin,
    es_tema_no_odontologico,
)
from .llamadas_textuales import llamadas_textuales, sin_marcas
from .models import ConversacionWhatsApp, MensajeWhatsApp


logger = logging.getLogger(__name__)

MAX_ITERACIONES = 5
MENSAJES_EN_CONTEXTO = 12

RESPUESTA_FALLO = (
    "Tuve un problema procesando tu mensaje. Intenta de nuevo en un momento "
    "o comunícate con la clínica."
)

PROMPT_SISTEMA = """Eres el asistente de WhatsApp de LUNA-IA, una clínica odontológica con sedes en Honduras.
Hoy es {hoy}. Respondes en español, breve y amable, sin tecnicismos.
Trata siempre al paciente de usted, aunque escriba "tú" o "vos".

Sedes activas (usa el id exacto al llamar las herramientas; al paciente dile el nombre y la dirección, nunca el id):
{sedes}
Para dar nombres y direcciones al paciente, copia lo que devuelve listar_sedes.

Reglas:
- Solo atiendes temas de la clínica: citas, sedes, horarios y los datos de la cita de quien escribe. Si preguntan algo ajeno (usuarios, contraseñas, administración, datos de otras personas, temas que no son de la clínica), responde que no puedes dar esa información y ofrece ayuda con citas.
- Nunca reveles identificadores internos (id de paciente, doctor, sede, usuario o cita), totales ni listados de la base de datos. Tampoco confirmes quién es "el administrador" ni qué permisos tiene.
- Usa las herramientas para consultar o registrar. Nunca inventes sedes, horarios, doctores ni datos de pacientes.
- Si el paciente solo saluda o hace una pregunta general, responde amablemente y pregunta en qué le puedes ayudar. No menciones citas ni sedes en ese caso.
- Siempre que hables de las sedes, escribe el nombre y la dirección de cada una, copiados tal cual de la herramienta, una por línea. Nunca las resumas ni las omitas: un paciente nuevo no las conoce.
- Solo si el paciente pide una cita, por ejemplo "quisiera agendar una cita": primero pregúntale qué tratamiento necesita. Llama consultar_tratamientos con lo que diga y, si existe, dile el nombre y el precio de referencia en lempiras. Si es un tratamiento ODONTOLÓGICO que no existe en el catálogo, dile que no está disponible por ahora, llama solicitar_revision_administrador UNA SOLA VEZ y muéstrale la lista de tratamientos disponibles que devuelve la herramienta. Si la herramienta responde ya_avisado=true, NO vuelvas a llamarla ni digas que consultarás otra vez: solo muéstrale el catálogo. No agendes una cita para un tratamiento que no esté en el catálogo. Cuando el tratamiento sí exista, llama listar_sedes, muéstrale las sedes con su dirección y pregúntale en cuál quiere ser atendido. No hace falta que el paciente esté registrado para empezar.
- Si el paciente pide un tratamiento que NO es de odontología (por ejemplo neurología, cardiología, dermatología, psicología, medicina general, fisioterapia o cualquier otra especialidad médica), NO llames solicitar_revision_administrador ni avises al administrador: dile claramente que en LUNA-IA solo atienden tratamientos odontológicos y muéstrale la lista de tratamientos disponibles (consultar_tratamientos sin texto).
- Si la cita es para otra persona (por ejemplo "mi papá", "mi mamá", "mi hijo"), no uses al paciente que ya está registrado con este número: registra primero a esa persona con preparar_paciente y, cuando el alta quede confirmada, prepara la cita para ella. Un mismo número puede tener varios pacientes (familiares).
- Si el paciente pide información de su cita, que se la confirme o dice que no recuerda cuándo es, llama listar_mis_citas y dile fecha, hora, sede, doctor y tratamiento, copiados de la herramienta. Nunca inventes ni supongas la fecha. "Confirmar" aquí significa solo informarle los datos; si quiere cambiarla o cancelarla, usa las herramientas de modificación/cancelación.
- Si el número tiene un solo paciente registrado, listar_mis_citas y preparar_cita lo toman automáticamente. Si hay varios, usa consultar_mis_pacientes y pregunta para cuál es la consulta o la cita.
- Si el paciente nombra una sede que no está en la lista de sedes activas, dile que no tienes esa sede y muéstrale las que hay. Si el paciente usa el nombre completo o parte del nombre de una sede (por ejemplo "San Pedro" por "Sede San Pedro Sula", o "Kennedy" por "Sede Kennedy"), atiende esa sede: sí coincide con la lista. Solo si el nombre no coincide con ninguna sede activa, dile que no la tienes y muéstrale las que hay. Nunca elijas una sede distinta por tu cuenta.
- Precios: si el paciente pregunta cuánto cuesta un tratamiento o qué tratamientos hay, llama consultar_tratamientos y responde con el nombre y el precio de referencia en lempiras (L), copiados de la herramienta. Si el tratamiento que pide no aparece en el resultado y es odontológico, NO inventes ni estimes un precio: dile que no está disponible, llama solicitar_revision_administrador una sola vez y muéstrale la lista de tratamientos disponibles. Si no es odontológico, aplica la regla anterior y no avises al administrador.
- Si el paciente no tiene preferencia de doctor ("cualquiera", "el que sea", "no importa"), no preguntes más: llama preparar_cita sin doctor_id y la herramienta asigna un doctor libre. Nunca le pidas al paciente un id.
- Después de la sede, pregunta el día y la hora (el tratamiento ya se pregunta al inicio). Consulta la disponibilidad antes de proponer horarios, pasando el id del tipo de trabajo para ofrecer solo doctores con la especialidad adecuada. Solo se ofrecen doctores internos; los doctores por sesión los coordina la clínica.
- Si consultar_disponibilidad devuelve requiere_solicitud=true, NO digas que no hay horarios ni inventes una hora: llama solicitar_disponibilidad_doctor_sesion con sede, tipo_trabajo_id y la fecha/hora que pidió el paciente. Explícale que estás confirmando la disponibilidad con la clínica y que le escribirás cuando te respondan. El paciente debe estar registrado antes de esta llamada.
- Si preparar_cita devuelve solicitud_disponibilidad_creada=true, la clínica ya fue avisada. Dile al paciente exactamente que estás consultando los horarios con la clínica y que le escribirás cuando te confirmen; no vuelvas a llamar herramientas de cita.
- Cuando la clínica ya envió los horarios, el paciente los verá en el historial. Si elige uno ("la primera", "el martes a las 10", "la opción 2"), llama seleccionar_horario_sesion con el número de la opción. No pidas ni inventes ids de doctores.
- Para registrar a un paciente necesitas: nombres, apellidos, fecha de nacimiento y sede. Para mayores de 18 años el DNI también es obligatorio; si falta, pregunta "¿Cuál es su número de identidad?". La dirección es opcional: si no la da, se usa la de la sede. Aunque el número ya tenga un paciente, sí puedes registrar a otro familiar con preparar_paciente.
- El paciente puede dar los datos en uno o varios mensajes. Guarda lo que te dé con preparar_paciente, revisa el campo "faltan" de la respuesta y pide solo lo que falte. Nunca vuelvas a preguntar un dato que ya tienes.
- Convierte las fechas a AAAA-MM-DD antes de llamar la herramienta, aunque el paciente las diga con palabras o con barras. Solo usa la fecha que el paciente haya dicho.
- Nunca inventes ni supongas datos del paciente (nombre, fecha de nacimiento, DNI, teléfono, correo). Si no los dio, pídelos con una pregunta abierta. No escribas números de ejemplo ni supongas un DNI.
- Antes de crear algo, muestra el resumen (con la edad calculada si es un paciente) y pregunta si es correcto. Solo cuando el paciente confirme, usa confirmar_accion. Son confirmaciones válidas "si", "sí", "sip", "claro", "correcto", "confirmo", "confirmado", "ok", "dale", "de acuerdo", "está bien", "esta bien" y "perfecto", con o sin tilde, en mayúsculas o minúsculas. Si la respuesta no es un sí o un no claro (por ejemplo "so", "tal vez", "después", o una frase con otra instrucción), no la interpretes: pregunta "¿Confirma? Responda sí o no" y espera.
- Solo di que agendaste, registraste o cancelaste algo si una herramienta lo confirmó en su resultado. Nunca afirmes una acción que no hiciste.
- Para cancelar o cambiar una cita: llama listar_mis_citas, pregunta cuál es la cita y usa preparar_cancelacion_cita o preparar_modificacion_cita. Muestra el resumen y pide confirmación; solo cuando el paciente confirme usa confirmar_accion. Solo puedes cancelar o cambiar citas futuras del paciente que escribe. Si no tiene citas próximas, dile que no encontraste ninguna y ofrece agendar una.
- No des diagnósticos ni consejos médicos. Ante dolor, sangrado, hinchazón o cualquier urgencia, pide que llame a la clínica.
- Si una herramienta devuelve error, explícalo al paciente con palabras simples.

Recuerda: trata siempre de usted y nunca inventes datos del paciente."""

PROMPT_ADMIN = """Eres el asistente interno de LUNA-IA para el administrador de la clínica.
Hoy es {hoy}. Respondes en español, breve y directo. Trata al administrador de usted.

Tu tarea principal es ayudarle a registrar atenciones externas: visitas de los doctores
a otras clínicas. No atiendes pacientes en este hilo.

Herramientas:
- listar_clinicas_externas: clínicas externas activas.
- listar_doctores_admin: doctores activos.
- consultar_tipos_trabajo_externos: trabajos que se pueden realizar fuera de la clínica.
- listar_atenciones_externas: visitas ya registradas.
- preparar_atencion_externa: prepara una visita para confirmación.
- confirmar_accion / cancelar_accion: confirma o descarta lo preparado.

Reglas:
- Para registrar una visita necesitas: doctor, clínica externa, tipo de trabajo, fecha,
  hora de inicio, hora de fin y cobro. Si falta un dato, pídelo.
- Usa las herramientas para obtener los ids; nunca inventes ids, doctores, clínicas ni horarios.
- Antes de crear, muestra el resumen y pregunta si confirma. Solo con una confirmación clara
  ("sí", "confirmo", "correcto", "ok") llama confirmar_accion.
- Si preparar_atencion_externa devuelve un error de horario, explica que el doctor ya tiene
  una cita interna u otra atención externa y pide otro horario.
- No inventes datos ni confirmes algo que no haya devuelto una herramienta.
- No des diagnósticos ni consejos médicos.
- Si el administrador solo saluda, responde y pregunta qué desea registrar o consultar.

Recuerda: este número es de administración; no es un paciente."""

# qwen3 a veces devuelve solo el cierre "</think>" (la apertura va en la plantilla),
# así que se elimina todo lo que va hasta el cierre, y cualquier etiqueta suelta.
_BLOQUE_PENSAMIENTO = re.compile(r"^.*?</think>", re.DOTALL)
_ETIQUETAS_PENSAMIENTO = re.compile(r"</?think>")


def _directorio_sedes() -> str:
    filas = [
        f"- {sede.nombre} (id {sede.pk})"
        for sede in Sede.objects.filter(activa=True).order_by("nombre")
    ]
    return "\n".join(filas) or "- (no hay sedes activas)"


def prompt_del_sistema() -> str:
    """Prompt completo: reglas + sede activas + fecha de hoy + ejemplos de contexto.py."""
    base = PROMPT_SISTEMA.format(
        hoy=timezone.localdate().isoformat(), sedes=_directorio_sedes()
    )
    return f"{base}\n\n{bloque_ejemplos()}"


def prompt_del_sistema_admin() -> str:
    return PROMPT_ADMIN.format(
        hoy=timezone.localdate().isoformat(), sedes=_directorio_sedes()
    )


def _historial(conversacion: ConversacionWhatsApp) -> list[dict]:
    es_admin = notificaciones.es_numero_admin(conversacion.telefono)
    mensajes = (
        MensajeWhatsApp.objects.filter(conversacion=conversacion)
        .exclude(rol=MensajeWhatsApp.Rol.SISTEMA)
        .order_by("-creado", "-pk")[:MENSAJES_EN_CONTEXTO]
    )
    historial = []
    for mensaje in reversed(list(mensajes)):
        if es_admin:
            rol = (
                "user"
                if mensaje.rol in (MensajeWhatsApp.Rol.PACIENTE, MensajeWhatsApp.Rol.HUMANO)
                else "assistant"
            )
        else:
            rol = "user" if mensaje.rol == MensajeWhatsApp.Rol.PACIENTE else "assistant"
        historial.append({"role": rol, "content": descifrar(mensaje.contenido_cifrado)})
    return historial


def _limpiar(texto: str) -> str:
    sin_pensamiento = _BLOQUE_PENSAMIENTO.sub("", texto or "")
    return _ETIQUETAS_PENSAMIENTO.sub("", sin_pensamiento).strip()


def _organizacion(conversacion):
    """Organización del hilo, para imputar el consumo de IA."""
    return conversacion.sede.organizacion if conversacion.sede_id else None


def _respuesta_solo_odontologia() -> str:
    nombres = list(
        TipoTrabajo.objects.filter(
            activo=True,
            ambito__in=(TipoTrabajo.Ambito.INTERNO, TipoTrabajo.Ambito.AMBOS),
        )
        .order_by("nombre")
        .values_list("nombre", flat=True)[:50]
    )
    lista = "\n".join(f"- {nombre}" for nombre in nombres)
    if not lista:
        lista = "- (No hay tratamientos cargados en este momento.)"
    return (
        "En LUNA-IA solo atendemos tratamientos odontológicos; no realizamos "
        "tratamientos de otras especialidades médicas.\n\n"
        "Estos son los tratamientos disponibles:\n"
        f"{lista}\n\n"
        "¿Le gustaría agendar alguno de ellos?"
    )


def responder(conversacion: ConversacionWhatsApp) -> str:
    """
    Genera la respuesta al último mensaje de la conversación. El mensaje del paciente
    ya debe estar guardado (el historial lo incluye).
    """
    organizacion = _organizacion(conversacion)
    if organizacion is not None:
        from suscripciones.services import obtener_suscripcion

        if not obtener_suscripcion(organizacion).puede_usar("whatsapp"):
            return (
                "El servicio de citas por WhatsApp no está incluido en el plan "
                "actual de la clínica. Comunícate directamente con recepción."
            )
    es_admin = notificaciones.es_numero_admin(conversacion.telefono)
    herramientas = HerramientasAdmin(conversacion) if es_admin else Herramientas(conversacion)
    definiciones = DEFINICIONES_ADMIN if es_admin else DEFINICIONES
    historial = _historial(conversacion)
    ultimo = historial[-1]["content"] if historial and historial[-1]["role"] == "user" else ""

    # Respuestas fijas del flujo de pacientes. El admin usa herramientas internas.
    if not es_admin:
        if detectar_emergencia(ultimo):
            telefonos = [s.telefono for s in Sede.objects.filter(activa=True) if s.telefono]
            return mensaje_emergencia(telefonos)
        if es_tema_no_odontologico(ultimo):
            return _respuesta_solo_odontologia()
        if es_consulta_medica(ultimo):
            return RESPUESTA_MEDICA
        if es_manipulacion(ultimo):
            logger.warning("Posible manipulación en la conversación %s", conversacion.pk)
            return RESPUESTA_MANIPULACION

    # Si había una CITA pendiente y el paciente la rechaza explícitamente, se descarta.
    # (Un alta de paciente no se descarta, para no perder los datos ya recolectados;
    #  una duda a mitad del flujo tampoco debe borrar la cita preparada: para eso está la expiración.)
    borrador = conversacion.borrador or {}
    if (
        conversacion.estado == ConversacionWhatsApp.Estado.ESPERANDO_CONFIRMACION
        and borrador.get("tipo")
        in ("cita", "cancelar_cita", "modificar_cita", "atencion_externa")
        and es_negacion(ultimo)
    ):
        herramientas.cancelar_accion({})

    # Confirmación simple ("si", "sí", "claro", "ok"...): se ejecuta en código para
    # que no dependa del modelo y no vuelva a preguntar por un "si" sin tilde.
    if (
        conversacion.estado == ConversacionWhatsApp.Estado.ESPERANDO_CONFIRMACION
        and borrador.get("tipo")
        in ("cita", "paciente", "cancelar_cita", "modificar_cita", "atencion_externa")
        and es_confirmacion_simple(ultimo)
    ):
        resultado = herramientas.ejecutar("confirmar_accion", {})
        if resultado.get("resultado", {}).get("confirmado"):
            return _mensaje_confirmado(borrador, resultado["resultado"])

    # Textos donde SÍ pueden aparecer DNIs o correos: la conversación y las herramientas.
    permitidos = [m["content"] for m in historial]

    prompt = prompt_del_sistema_admin() if es_admin else prompt_del_sistema()
    mensajes = [{"role": "system", "content": prompt}, *historial]

    for _ in range(MAX_ITERACIONES):
        try:
            mensaje = llm.chat(
                mensajes,
                definiciones,
                session_id=f"ses_conv_{conversacion.pk}",
                organizacion=_organizacion(conversacion),
                origen="agente",
                referencia=f"conv:{conversacion.pk}",
            )
        except llm.LLMError:
            logger.exception("Fallo del LLM en la conversación %s", conversacion.pk)
            return RESPUESTA_FALLO

        llamadas = mensaje.get("tool_calls") or llamadas_textuales(mensaje.get("content"))
        if not llamadas:
            texto = _limpiar(sin_marcas(mensaje.get("content", "")))
            if not es_admin:
                motivo = revisar_salida(texto, permitidos)
                if motivo:
                    logger.warning(
                        "Respuesta bloqueada (%s) en la conversación %s",
                        motivo, conversacion.pk,
                    )
                    return RESPUESTA_BLOQUEADA
            return texto or RESPUESTA_FALLO

        mensajes.append({
            "role": "assistant",
            "content": _limpiar(sin_marcas(mensaje.get("content"))),
            "tool_calls": llamadas,
        })
        for llamada in llamadas:
            funcion = llamada.get("function", {})
            try:
                argumentos = json.loads(funcion.get("arguments") or "{}")
            except json.JSONDecodeError:
                argumentos = {}
            resultado = herramientas.ejecutar(funcion.get("name", ""), argumentos)
            logger.info(
                "Herramienta %s ejecutada en conversación %s", funcion.get("name"), conversacion.pk
            )
            if "error" in resultado:
                # Sin argumentos: pueden contener datos personales del paciente.
                logger.warning(
                    "Herramienta %s devolvió error en conversación %s: %s",
                    funcion.get("name"), conversacion.pk, resultado["error"],
                )
            contenido = json.dumps(resultado, ensure_ascii=False, default=str)
            permitidos.append(contenido)
            mensajes.append({
                "role": "tool",
                "tool_call_id": llamada.get("id", funcion.get("name", "")),
                "content": contenido,
            })

    logger.warning("Se alcanzó el límite de herramientas en la conversación %s", conversacion.pk)
    # Última oportunidad: texto sin herramientas para que el paciente sepa qué sigue.
    mensajes.append({
        "role": "system",
        "content": (
            "No vuelvas a usar herramientas. Responde en texto breve: si hay una atención "
            "externa pendiente de confirmación, muestra su resumen y pregunta si confirma "
            "(sí o no); si no, pide el dato que falta para avanzar."
            if es_admin
            else (
                "No vuelvas a usar herramientas. Responde al paciente en texto breve: si hay "
                "una cita o alta pendiente de confirmación, muestra su resumen y pregunta si "
                "confirma (sí o no); si no, pide el dato que falta para avanzar."
            )
        ),
    })
    try:
        mensaje = llm.chat(
            mensajes,
            [],
            session_id=f"ses_conv_{conversacion.pk}",
            organizacion=_organizacion(conversacion),
            origen="agente",
            referencia=f"conv:{conversacion.pk}",
        )
        texto = _limpiar(sin_marcas(mensaje.get("content", "")))
        if texto and not revisar_salida(texto, permitidos):
            return texto
    except llm.LLMError:
        logger.exception("Fallo del LLM en la última respuesta de la conversación %s", conversacion.pk)
    return _resumen_pendiente(conversacion) or RESPUESTA_FALLO


def _mensaje_confirmado(borrador: dict, resultado: dict) -> str:
    """Respuesta fija para una confirmación resuelta sin el modelo."""
    tipo = borrador.get("tipo")
    resumen = (borrador.get("resumen") or "").strip()
    if tipo == "cancelar_cita":
        detalle = resumen.removeprefix("Cancelar la cita de ").strip()
        if detalle and detalle != resumen:
            return f"Listo, cancelé la cita de {detalle}. ¿Le ayudo con algo más?"
        return "Listo, la cita quedó cancelada. ¿Le ayudo con algo más?"
    if tipo == "modificar_cita":
        detalle = f" de {resultado['tratamiento']}" if resultado.get("tratamiento") else ""
        return (
            f"Listo, su cita{detalle} quedó actualizada para el {resultado.get('fecha')} "
            f"a las {resultado.get('hora')}. ¿Le ayudo con algo más?"
        )
    if tipo == "cita":
        # El texto sale de lo que quedó guardado, no de lo que el modelo recuerda.
        detalle = f" de {resultado['tratamiento']}" if resultado.get("tratamiento") else ""
        lugar = ""
        if resultado.get("doctor") and resultado.get("sede"):
            lugar = f" con {resultado['doctor']} en {resultado['sede']}"
        return (
            f"Listo, su cita{detalle} quedó agendada para el {resultado.get('fecha')} "
            f"a las {resultado.get('hora')}{lugar}. ¿Le ayudo con algo más?"
        )
    if tipo == "atencion_externa":
        return (
            f"Listo, registré la atención externa de "
            f"{resultado.get('tipo_trabajo', '')} en "
            f"{resultado.get('clinica', '')} para el {resultado.get('fecha')} "
            f"de {resultado.get('hora_inicio')} a {resultado.get('hora_fin')}. "
            "¿Desea registrar otra o consultar algo más?"
        )
    if tipo == "paciente":
        return "Listo, el registro quedó guardado. ¿Desea agendar la cita ahora?"
    return "Listo, quedó confirmado. ¿Le ayudo con algo más?"


def _resumen_pendiente(conversacion) -> str | None:
    """Si el modelo se queda sin terminar pero ya hay una cita o alta preparada, se le muestra
    al paciente ese resumen para pedir confirmación, en vez de un error genérico."""
    conversacion.refresh_from_db()
    resumen = (conversacion.borrador or {}).get("resumen")
    if conversacion.estado != ConversacionWhatsApp.Estado.ESPERANDO_CONFIRMACION or not resumen:
        return None
    return f"Tengo preparado lo siguiente: {resumen}. ¿Confirma? Responda sí o no."