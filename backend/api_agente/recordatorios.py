"""
Recordatorios automáticos de citas por WhatsApp (plan §7.11 y §15.4).

n8n solo agenda la ejecución (por ejemplo, todos los días a las 16:00) y llama a
`/api/agente/recordatorios/enviar/`. Django decide qué citas corresponden, arma el
texto, envía por Evolution, evita duplicados y también entrega el resumen del día
siguiente al administrador.

La respuesta del paciente ("1", "sí", "no podré", "3"...) se interpreta en
código y nunca pasa por el LLM. Así una confirmación no depende del modelo ni
gasta tokens.
"""

import logging
import re
import unicodedata
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db.models import F
from django.utils import timezone

from agenda.models import Atencion

from . import evolution, notificaciones
from .cifrado import cifrar
from .models import ConversacionWhatsApp, MensajeWhatsApp, RecordatorioCita

logger = logging.getLogger(__name__)

DIAS_SEMANA = [
    "lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo",
]

# Minutos que se espera antes de reintentar un envío que quedó a medias
# (por ejemplo, el worker se cayó después de marcar "enviando").
REINTENTO_ENVIANDO_MINUTOS = 15

OPCION_CONFIRMAR = "confirmar"
OPCION_NO_ASISTIRA = "no_asistira"
OPCION_REPROGRAMAR = "reprogramar"

RESPUESTA_CONFIRMADA = (
    "¡Gracias, {nombre}! Su cita del {fecha} a las {hora} en {sede} quedó confirmada. "
    "Lo esperamos."
)
RESPUESTA_NO_ASISTIRA = (
    "Gracias por avisarnos, {nombre}. Anotamos que no podrá asistir a su cita del "
    "{fecha} a las {hora} en {sede}. Si desea otra fecha u hora, responda 3 y con "
    "gusto le ayudamos a reprogramarla."
)
RESPUESTA_REPROGRAMAR = (
    "Con gusto le ayudamos a cambiar su cita del {fecha} a las {hora} en {sede}. "
    "Dígame qué día y hora le quedan mejor y le confirmamos la nueva cita."
)
RESPUESTA_YA_RESPONDIDO = (
    "Ya tenemos registrada su respuesta para la cita del {fecha}. Si necesita algo "
    "más, escriba y con gusto le ayudamos."
)


# ---------------------------------------------------------------------------
# Utilidades de fechas y teléfonos
# ---------------------------------------------------------------------------


def fecha_por_defecto():
    """El recordatorio se manda un día antes (configurable)."""
    dias = max(0, int(getattr(settings, "RECORDATORIOS_DIAS_ANTICIPACION", 1)))
    return timezone.localdate() + timedelta(days=dias)


def fecha_valida(valor):
    """Convierte AAAA-MM-DD a date; si no es válida, usa la fecha por defecto."""
    if not valor:
        return fecha_por_defecto()
    try:
        return timezone.datetime.strptime(str(valor)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return fecha_por_defecto()


def telefono_normalizado(valor: str) -> str:
    """Devuelve '+504XXXXXXXX' a partir de cualquier formato guardado."""
    digitos = "".join(c for c in (valor or "") if c.isdigit())
    if not digitos:
        return ""
    if digitos.startswith("504") and len(digitos) == 11:
        return f"+{digitos}"
    if len(digitos) == 8:
        return f"+504{digitos}"
    return f"+{digitos}"


def _fecha_con_dia(fecha) -> str:
    return f"{DIAS_SEMANA[fecha.weekday()]} {fecha.strftime('%d/%m/%Y')}"


def _hora(valor) -> str:
    # Recién creado, Django puede devolver la hora como texto ("10:00:00").
    if hasattr(valor, "strftime"):
        return valor.strftime("%H:%M")
    return str(valor)[:5]


def _lempiras(valor) -> str:
    try:
        return f"L {Decimal(valor):,.2f}"
    except (InvalidOperation, TypeError, ValueError):
        return "L 0.00"


# ---------------------------------------------------------------------------
# Plantillas
# ---------------------------------------------------------------------------


MARCADOR_RECORDATORIO = "Responda con una opción:"


def parece_recordatorio(texto: str) -> bool:
    """Reconoce el eco del recordatorio antes de que se guarde su wa_message_id.

    WhatsApp puede devolver el evento `fromMe` casi al instante; si aún no está
    registrado, el webhook no debe confundirlo con una persona de la clínica y
    pausar el hilo.
    """
    return MARCADOR_RECORDATORIO in (texto or "")


def texto_recordatorio(cita) -> str:
    paciente = cita.paciente
    nombre = (paciente.nombres or "").strip()
    return (
        f"Hola {nombre} 👋\n"
        f"Le recordamos su cita en {cita.sede.nombre}:\n"
        f"📅 {_fecha_con_dia(cita.fecha)} a las {_hora(cita.hora_inicio)}\n"
        f"🦷 {cita.tipo_trabajo.nombre}\n"
        f"👨‍⚕️ {cita.doctor.nombres} {cita.doctor.apellidos}\n"
        f"📍 {cita.sede.direccion}\n\n"
        f"{MARCADOR_RECORDATORIO}\n"
        "1. Sí, asistiré\n"
        "2. No podré asistir\n"
        "3. Quiero cambiar la fecha u hora"
    )


def _linea_cita(cita, recordatorio=None) -> str:
    estado = ""
    if recordatorio is not None:
        estado = f" · {recordatorio.get_estado_display().lower()}"
    return (
        f"• {_hora(cita.hora_inicio)} · {cita.paciente.nombres} "
        f"{cita.paciente.apellidos} · {cita.tipo_trabajo.nombre} · "
        f"Dr. {cita.doctor.nombres} {cita.doctor.apellidos}{estado}"
    )


def texto_resumen_admin(fecha, citas=None, recordatorios=None) -> str:
    """Mensaje con las citas del día para que el administrador se programe."""
    citas = list(citas if citas is not None else citas_para(fecha))
    recordatorios = recordatorios if recordatorios is not None else {
        r.atencion_id: r
        for r in RecordatorioCita.objects.filter(
            atencion__in=citas, fecha_cita=fecha
        ).select_related("atencion")
    }

    if not citas:
        return (
            f"Resumen de citas para {_fecha_con_dia(fecha)}\n"
            "No hay citas agendadas para ese día."
        )

    confirmadas = 0
    no_asistiran = 0
    for cita in citas:
        recordatorio = recordatorios.get(cita.pk)
        if recordatorio and recordatorio.estado == RecordatorioCita.Estado.NO_ASISTIRA:
            no_asistiran += 1
        elif (
            recordatorio
            and recordatorio.estado == RecordatorioCita.Estado.CONFIRMADO
        ) or cita.estado == Atencion.Estado.CONFIRMADA:
            confirmadas += 1
    # El total siempre cuadra: confirmadas + por confirmar + no asistirán.
    por_confirmar = len(citas) - confirmadas - no_asistiran
    ingresos = sum((c.precio_paciente or Decimal("0")) for c in citas)

    lineas = [
        f"Resumen de citas para {_fecha_con_dia(fecha)}",
        f"Total: {len(citas)} citas · Confirmadas: {confirmadas} · "
        f"Por confirmar: {por_confirmar} · No asistirán: {no_asistiran}",
        f"Ingreso estimado: {_lempiras(ingresos)}",
    ]

    sedes = {}
    for cita in sorted(citas, key=lambda c: (c.sede.nombre, c.hora_inicio)):
        sedes.setdefault(cita.sede.nombre, []).append(cita)

    for sede, lista in sedes.items():
        lineas.append("")
        lineas.append(f"Sede {sede}")
        lineas.extend(_linea_cita(c, recordatorios.get(c.pk)) for c in lista)

    return "\n".join(lineas)


# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------


def citas_para(fecha):
    """Citas que se atienden ese día y a las que tiene sentido recordar."""
    return (
        Atencion.objects.select_related(
            "paciente", "sede", "doctor", "tipo_trabajo"
        )
        .filter(
            fecha=fecha,
            estado__in=[Atencion.Estado.PENDIENTE, Atencion.Estado.CONFIRMADA],
            sede__activa=True,
            paciente__activo=True,
        )
        .order_by("sede__nombre", "hora_inicio", "pk")
    )


def recordatorio_activo(telefono):
    """Último recordatorio enviado pendiente de respuesta para ese número."""
    numero = telefono_normalizado(telefono)
    if not numero:
        return None
    return (
        RecordatorioCita.objects.select_related(
            "atencion__paciente", "atencion__sede", "atencion__doctor"
        )
        .filter(
            telefono=numero,
            estado=RecordatorioCita.Estado.ENVIADO,
            fecha_cita__gte=timezone.localdate(),
            atencion__estado__in=[Atencion.Estado.PENDIENTE, Atencion.Estado.CONFIRMADA],
        )
        .order_by("fecha_cita", "atencion__hora_inicio", "pk")
        .first()
    )


def hay_recordatorio_activo(telefono) -> bool:
    return recordatorio_activo(telefono) is not None


def recordatorio_reciente(telefono):
    """Respuesta ya registrada en los últimos días (evita reenviarla al LLM)."""
    numero = telefono_normalizado(telefono)
    if not numero:
        return None
    desde = timezone.localdate()
    return (
        RecordatorioCita.objects.select_related(
            "atencion__paciente",
            "atencion__sede",
            "atencion__doctor",
            "atencion__tipo_trabajo",
        )
        .filter(
            telefono=numero,
            fecha_cita__gte=desde,
            estado__in=[
                RecordatorioCita.Estado.CONFIRMADO,
                RecordatorioCita.Estado.NO_ASISTIRA,
                RecordatorioCita.Estado.REPROGRAMAR,
            ],
        )
        .order_by("-fecha_cita", "-respondido", "-pk")
        .first()
    )


# ---------------------------------------------------------------------------
# Interpretación de la respuesta del paciente
# ---------------------------------------------------------------------------


def _normalizar(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFD", (texto or "").lower())
    sin_tildes = "".join(c for c in descompuesto if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-zñ0-9\s]", " ", sin_tildes).strip()


_REPROGRAMAR = re.compile(
    r"\b(reprogram\w*|cambiar|cambiarla|cambiarlo|mover|reagendar|otra fecha|"
    r"otra hora|otro dia|diferir)\b"
)
_NO_ASISTIRA = re.compile(
    r"\b(no podre|no podre asistir|no puedo|no puedo asistir|no voy|no ire|"
    r"no asistire|mejor no|no gracias|cancelar|cancela|cancelamos)\b"
)
_CONFIRMAR = re.compile(
    r"^(si|sip|claro|confirmo|confirmado|correcto|ok|okay|dale|perfecto|"
    r"asistire|podre|estare|ahi estare|de acuerdo|por supuesto)\b"
)


def detectar_respuesta(texto: str):
    """
    Devuelve 'confirmar', 'no_asistira', 'reprogramar' o None.

    Reconoce los ids de los botones (`confirmar:12`), las opciones numeradas
    (1/2/3) y las frases naturales más comunes ("sí", "no podré", "cambiar").
    """
    limpio = (texto or "").strip().lower()
    if not limpio:
        return None

    boton = re.fullmatch(r"(confirmar|no_asistira|reprogramar)(:\d+)?", limpio)
    if boton:
        return boton.group(1)

    normalizado = _normalizar(limpio)
    if not normalizado:
        return None
    tokens = normalizado.split()
    if tokens[0] in {"1", "2", "3"} and len(tokens) <= 6:
        return {
            "1": OPCION_CONFIRMAR,
            "2": OPCION_NO_ASISTIRA,
            "3": OPCION_REPROGRAMAR,
        }[tokens[0]]
    if normalizado in {"opcion 1", "opcion 2", "opcion 3"}:
        return {
            "opcion 1": OPCION_CONFIRMAR,
            "opcion 2": OPCION_NO_ASISTIRA,
            "opcion 3": OPCION_REPROGRAMAR,
        }[normalizado]

    if _REPROGRAMAR.search(normalizado):
        return OPCION_REPROGRAMAR
    if normalizado in {"no", "nop", "nope", "nel"} or _NO_ASISTIRA.search(normalizado):
        return OPCION_NO_ASISTIRA
    # Solo se acepta una frase afirmativa corta: una pregunta larga que empiece
    # por "sí" no debe confirmar la cita.
    if _CONFIRMAR.search(normalizado) and len(normalizado.split()) <= 8:
        return OPCION_CONFIRMAR
    return None


# ---------------------------------------------------------------------------
# Envío
# ---------------------------------------------------------------------------


def _botones_recordatorio(recordatorio):
    return [
        {
            "id": f"{OPCION_CONFIRMAR}:{recordatorio.pk}",
            "texto": "Sí, asistiré",
        },
        {
            "id": f"{OPCION_NO_ASISTIRA}:{recordatorio.pk}",
            "texto": "No podré asistir",
        },
        {
            "id": f"{OPCION_REPROGRAMAR}:{recordatorio.pk}",
            "texto": "Cambiar fecha u hora",
        },
    ]


def _enviar_whatsapp(cita, recordatorio, texto):
    """Envía texto o botones (si están activos) y devuelve el id de WhatsApp."""
    if getattr(settings, "RECORDATORIOS_BOTONES", False):
        try:
            return evolution.enviar_botones(
                recordatorio.telefono,
                f"Recordatorio de cita · {cita.sede.nombre}",
                texto,
                _botones_recordatorio(recordatorio),
                pie="LUNA-IA · Clínica Odontológica",
            )
        except evolution.EvolutionError:
            logger.exception(
                "No se pudieron enviar botones a %s; se envía texto",
                recordatorio.telefono,
            )
    return evolution.enviar_texto(recordatorio.telefono, texto)


def _registrar_mensaje(telefono, texto, wa_id):
    """Guarda el recordatorio como mensaje del agente para reconocer su eco."""
    if not wa_id:
        return
    try:
        conversacion, _ = ConversacionWhatsApp.objects.get_or_create(
            telefono=telefono
        )
        MensajeWhatsApp.objects.get_or_create(
            wa_message_id=wa_id,
            defaults={
                "conversacion": conversacion,
                "rol": MensajeWhatsApp.Rol.AGENTE,
                "tipo": MensajeWhatsApp.Tipo.TEXTO,
                "contenido_cifrado": cifrar(texto),
            },
        )
    except Exception:
        logger.exception("No se pudo registrar el recordatorio enviado a %s", telefono)


def _marcar(pk, **campos):
    RecordatorioCita.objects.filter(pk=pk).update(
        actualizado=timezone.now(), **campos
    )


def _enviar_cita(cita, fecha, forzar=False, permitir_reenvio=False):
    """
    Crea (si hace falta) y envía el recordatorio de una cita.

    `permitir_reenvio` lo usa el envío individual del panel: con `forzar=True`
    vuelve a mandar un recordatorio que ya estaba en `enviado` (por ejemplo, si
    el paciente dice que no le llegó). Nunca reenvía uno que ya fue respondido.
    Devuelve `{estado, motivo, recordatorio_id}`.
    """
    telefono = telefono_normalizado(cita.paciente.telefono)
    if not telefono:
        return {
            "estado": "sin_telefono",
            "motivo": "El paciente no tiene teléfono",
            "recordatorio_id": None,
            "enviado_ahora": False,
        }

    recordatorio, _ = RecordatorioCita.objects.get_or_create(
        atencion=cita,
        fecha_cita=fecha,
        defaults={"telefono": telefono},
    )
    if not recordatorio.telefono:
        recordatorio.telefono = telefono
        recordatorio.save(update_fields=["telefono", "actualizado"])

    if (
        permitir_reenvio
        and forzar
        and recordatorio.estado == RecordatorioCita.Estado.ENVIADO
    ):
        RecordatorioCita.objects.filter(
            pk=recordatorio.pk, estado=RecordatorioCita.Estado.ENVIADO
        ).update(
            estado=RecordatorioCita.Estado.PENDIENTE,
            respuesta="",
            respondido=None,
            respuesta_enviada=False,
            actualizado=timezone.now(),
        )
        recordatorio.refresh_from_db()

    if recordatorio.estado in RecordatorioCita.ESTADOS_FINALES:
        motivo = (
            "El paciente ya respondió"
            if recordatorio.estado
            in {
                RecordatorioCita.Estado.CONFIRMADO,
                RecordatorioCita.Estado.NO_ASISTIRA,
                RecordatorioCita.Estado.REPROGRAMAR,
            }
            else "Ya se envió"
        )
        return {
            "estado": recordatorio.estado,
            "motivo": motivo,
            "recordatorio_id": recordatorio.pk,
            "enviado_ahora": False,
        }

    if recordatorio.estado == RecordatorioCita.Estado.ENVIANDO:
        limite = timezone.now() - timedelta(minutes=REINTENTO_ENVIANDO_MINUTOS)
        if recordatorio.actualizado >= limite or not forzar:
            return {
                "estado": "enviando",
                "motivo": "Envío en curso",
                "recordatorio_id": recordatorio.pk,
                "enviado_ahora": False,
            }

    # Reclamo atómico: si otro proceso lo tomó, no se envía dos veces.
    tomado = (
        RecordatorioCita.objects.filter(pk=recordatorio.pk)
        .exclude(estado__in=RecordatorioCita.ESTADOS_FINALES)
        .update(
            estado=RecordatorioCita.Estado.ENVIANDO,
            intentos=F("intentos") + 1,
            actualizado=timezone.now(),
        )
    )
    if not tomado:
        return {
            "estado": "omitido",
            "motivo": "Otro proceso lo tomó",
            "recordatorio_id": recordatorio.pk,
            "enviado_ahora": False,
        }

    recordatorio.refresh_from_db()
    texto = texto_recordatorio(cita)
    try:
        wa_id = _enviar_whatsapp(cita, recordatorio, texto)
    except Exception as error:
        logger.exception("No se pudo enviar el recordatorio de la cita %s", cita.pk)
        _marcar(
            recordatorio.pk,
            estado=RecordatorioCita.Estado.ERROR,
            ultimo_error=str(error)[:255],
            enviado=timezone.now(),
        )
        return {
            "estado": "error",
            "motivo": str(error)[:120],
            "recordatorio_id": recordatorio.pk,
            "enviado_ahora": False,
        }

    _marcar(
        recordatorio.pk,
        estado=RecordatorioCita.Estado.ENVIADO,
        enviado=timezone.now(),
        wa_message_id=wa_id or "",
        mensaje=texto,
        ultimo_error="",
    )
    _registrar_mensaje(telefono, texto, wa_id)
    return {
        "estado": "enviado",
        "motivo": "",
        "recordatorio_id": recordatorio.pk,
        "enviado_ahora": True,
    }


def enviar_recordatorios(fecha=None, forzar=False):
    """
    Crea y envía los recordatorios de las citas de `fecha` (por defecto mañana).

    Idempotente: no reenvía los que ya tienen respuesta o ya se enviaron. Los
    errores se reintentan en la siguiente llamada; `forzar=True` permite además
    recuperar un envío que quedó atascado en "enviando". Devuelve un resumen con
    contadores y el detalle de cada cita.

    Para mandar uno solo (citas recién creadas, pruebas, reenvíos) usar
    `enviar_recordatorio_individual`.
    """
    fecha = fecha if isinstance(fecha, timezone.datetime) else fecha_valida(fecha)
    if isinstance(fecha, timezone.datetime):
        fecha = fecha.date()

    resumen = {
        "fecha": fecha.isoformat(),
        "total": 0,
        "enviados": 0,
        "omitidos": 0,
        "errores": 0,
        "sin_telefono": 0,
        "citas": [],
    }
    if not getattr(settings, "RECORDATORIOS_WHATSAPP", True):
        resumen["deshabilitado"] = True
        return resumen

    for cita in citas_para(fecha):
        resumen["total"] += 1
        resultado = _enviar_cita(cita, fecha, forzar=forzar)
        estado = resultado["estado"]
        if resultado["enviado_ahora"]:
            resumen["enviados"] += 1
        elif estado == "error":
            resumen["errores"] += 1
        elif estado == "sin_telefono":
            resumen["sin_telefono"] += 1
        else:
            resumen["omitidos"] += 1
        resumen["citas"].append(
            {
                "atencion_id": cita.pk,
                "recordatorio_id": resultado["recordatorio_id"],
                "paciente": f"{cita.paciente.nombres} {cita.paciente.apellidos}",
                "hora": _hora(cita.hora_inicio),
                "sede": cita.sede.nombre,
                "estado": estado,
                "motivo": resultado["motivo"],
            }
        )

    return resumen


def enviar_recordatorio_individual(atencion_id, fecha=None, forzar=False):
    """
    Envía el recordatorio de una sola cita. Lo usa el botón de cada fila del
    panel; devuelve None si la cita no existe o no es de esa fecha.
    """
    fecha = fecha_valida(fecha)
    cita = citas_para(fecha).filter(pk=atencion_id).first()
    if cita is None:
        return None

    resultado = _enviar_cita(
        cita, fecha, forzar=forzar, permitir_reenvio=True
    )
    resultado.update(
        {
            "atencion_id": cita.pk,
            "fecha": fecha.isoformat(),
            "paciente": f"{cita.paciente.nombres} {cita.paciente.apellidos}",
            "hora": _hora(cita.hora_inicio),
            "sede": cita.sede.nombre,
        }
    )
    return resultado


def enviar_resumen_admin(fecha=None):
    """Manda al administrador el resumen de las citas del día indicado."""
    fecha = fecha_valida(fecha)
    citas = list(citas_para(fecha))
    recordatorios = {
        r.atencion_id: r
        for r in RecordatorioCita.objects.filter(
            atencion__in=citas, fecha_cita=fecha
        ).select_related("atencion")
    }
    texto = texto_resumen_admin(fecha, citas, recordatorios)
    enviados = notificaciones.enviar_a_administradores(texto)
    return {
        "fecha": fecha.isoformat(),
        "citas": len(citas),
        "enviados": enviados,
        "texto": texto,
    }


# ---------------------------------------------------------------------------
# Respuesta del paciente
# ---------------------------------------------------------------------------


def _texto_por_estado(recordatorio, opcion) -> str:
    cita = recordatorio.atencion
    datos = {
        "nombre": cita.paciente.nombres,
        "fecha": _fecha_con_dia(cita.fecha),
        "hora": _hora(cita.hora_inicio),
        "sede": cita.sede.nombre,
    }
    if opcion == OPCION_CONFIRMAR:
        return RESPUESTA_CONFIRMADA.format(**datos)
    if opcion == OPCION_NO_ASISTIRA:
        return RESPUESTA_NO_ASISTIRA.format(**datos)
    return RESPUESTA_REPROGRAMAR.format(**datos)


def _responder(conversacion, texto):
    wa_id = evolution.enviar_texto(conversacion.telefono, texto)
    MensajeWhatsApp.objects.create(
        conversacion=conversacion,
        rol=MensajeWhatsApp.Rol.AGENTE,
        tipo=MensajeWhatsApp.Tipo.TEXTO,
        wa_message_id=wa_id or None,
        contenido_cifrado=cifrar(texto),
    )
    return wa_id


def _notificar_cambio(recordatorio, opcion):
    cita = recordatorio.atencion
    etiqueta = (
        "NO asistirá"
        if opcion == OPCION_NO_ASISTIRA
        else "quiere cambiar su cita"
    )
    texto = "\n".join(
        [
            "Respuesta al recordatorio de cita",
            f"Paciente: {cita.paciente.nombres} {cita.paciente.apellidos}",
            f"Teléfono: {recordatorio.telefono}",
            f"Cita: {_fecha_con_dia(cita.fecha)} a las {_hora(cita.hora_inicio)}",
            f"Sede: {cita.sede.nombre}",
            f"Tratamiento: {cita.tipo_trabajo.nombre}",
            f"Respuesta: el paciente {etiqueta}.",
        ]
    )
    notificaciones.enviar_a_administradores(texto)


def _opcion_de_estado(estado):
    return {
        RecordatorioCita.Estado.CONFIRMADO: OPCION_CONFIRMAR,
        RecordatorioCita.Estado.NO_ASISTIRA: OPCION_NO_ASISTIRA,
        RecordatorioCita.Estado.REPROGRAMAR: OPCION_REPROGRAMAR,
    }.get(estado)


def _responder_pendiente(recordatorio):
    """Reintenta la respuesta si el envío anterior falló (tarea reintentada)."""
    opcion = _opcion_de_estado(recordatorio.estado)
    if not recordatorio.respuesta_enviada and opcion:
        conversacion, _ = ConversacionWhatsApp.objects.get_or_create(
            telefono=recordatorio.telefono
        )
        _responder(conversacion, _texto_por_estado(recordatorio, opcion))
        _marcar(recordatorio.pk, respuesta_enviada=True)
    return True


def procesar_respuesta(conversacion, texto) -> bool:
    """
    Aplica la respuesta del paciente a su recordatorio.

    Devuelve True si el mensaje era una respuesta al recordatorio y ya se
    atendió; False si debe seguir el flujo normal del agente.
    """
    opcion = detectar_respuesta(texto)
    if not opcion:
        return False

    telefono = telefono_normalizado(conversacion.telefono)

    # Si el envío de la confirmación anterior falló, Celery reintenta la tarea:
    # se reenvía solo la respuesta, sin volver a tocar la cita.
    pendiente = (
        RecordatorioCita.objects.filter(
            telefono=telefono,
            respondido__isnull=False,
            respuesta_enviada=False,
            estado__in=[
                RecordatorioCita.Estado.CONFIRMADO,
                RecordatorioCita.Estado.NO_ASISTIRA,
                RecordatorioCita.Estado.REPROGRAMAR,
            ],
            fecha_cita__gte=timezone.localdate() - timedelta(days=2),
        )
        .order_by("-respondido", "-pk")
        .first()
    )
    if pendiente is not None:
        return _responder_pendiente(pendiente)

    recordatorio = recordatorio_activo(conversacion.telefono)
    if recordatorio is None:
        reciente = recordatorio_reciente(conversacion.telefono)
        if reciente is not None:
            # El propio mensaje de "no podré" invita a responder 3 para
            # reprogramar. Se acepta aunque el recordatorio ya esté cerrado.
            if (
                opcion == OPCION_REPROGRAMAR
                and reciente.estado != RecordatorioCita.Estado.REPROGRAMAR
            ):
                actualizado = RecordatorioCita.objects.filter(pk=reciente.pk).update(
                    estado=RecordatorioCita.Estado.REPROGRAMAR,
                    respuesta=(texto or "")[:2000],
                    respondido=timezone.now(),
                    respuesta_enviada=False,
                    actualizado=timezone.now(),
                )
                if actualizado:
                    reciente.refresh_from_db()
                    _notificar_cambio(reciente, opcion)
                    _responder(conversacion, _texto_por_estado(reciente, opcion))
                    _marcar(reciente.pk, respuesta_enviada=True)
                    return True
            # Ya respondió: se evita que un segundo "sí" llegue al LLM como ambiguo.
            try:
                _responder(
                    conversacion,
                    RESPUESTA_YA_RESPONDIDO.format(fecha=_fecha_con_dia(reciente.atencion.fecha)),
                )
            except Exception:
                logger.exception("No se pudo responder al paciente %s", conversacion.telefono)
            return True
        return False

    # Reclamo atómico: dos mensajes seguidos ("sí" y luego "si") no aplican dos veces.
    destino = {
        OPCION_CONFIRMAR: RecordatorioCita.Estado.CONFIRMADO,
        OPCION_NO_ASISTIRA: RecordatorioCita.Estado.NO_ASISTIRA,
        OPCION_REPROGRAMAR: RecordatorioCita.Estado.REPROGRAMAR,
    }[opcion]
    tomado = RecordatorioCita.objects.filter(
        pk=recordatorio.pk, estado=RecordatorioCita.Estado.ENVIADO
    ).update(
        estado=destino,
        respuesta=(texto or "")[:2000],
        respondido=timezone.now(),
        respuesta_enviada=False,
        actualizado=timezone.now(),
    )
    if not tomado:
        recordatorio.refresh_from_db()
        if recordatorio.estado in RecordatorioCita.ESTADOS_FINALES:
            if recordatorio.respondido and not recordatorio.respuesta_enviada:
                return _responder_pendiente(recordatorio)
            return True
        return False

    recordatorio.refresh_from_db()

    if opcion == OPCION_CONFIRMAR:
        cita = recordatorio.atencion
        if cita.estado == Atencion.Estado.PENDIENTE:
            cita.estado = Atencion.Estado.CONFIRMADA
            # save() (no update()) para que django-simple-history registre el cambio.
            cita.save(update_fields=["estado", "actualizada"])
    elif opcion in (OPCION_NO_ASISTIRA, OPCION_REPROGRAMAR):
        _notificar_cambio(recordatorio, opcion)

    try:
        _responder(conversacion, _texto_por_estado(recordatorio, opcion))
    except Exception:
        # La tarea de Celery reintenta y `_responder_pendiente` solo reenvía la
        # respuesta, sin volver a aplicar el cambio en la cita.
        logger.exception("No se pudo confirmar la respuesta a %s", conversacion.telefono)
        raise
    _marcar(recordatorio.pk, respuesta_enviada=True)
    return True
