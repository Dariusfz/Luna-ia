import hmac
import json
import logging

from django.conf import settings
from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import disponibilidad_sesion, recordatorios, vigencia
from .cifrado import cifrar
from .models import ConfiguracionAgente, ConversacionWhatsApp, MensajeWhatsApp
from .tasks import procesar_admin, procesar_audio, procesar_recordatorio, procesar_texto

logger = logging.getLogger(__name__)

EVENTOS_MENSAJE = {"messages.upsert", "messages_upsert"}
TIPOS_TEXTO = {
    "conversation",
    "extendedTextMessage",
    # Respuestas a botones/listas del recordatorio de citas.
    "buttonsResponseMessage",
    "listResponseMessage",
    "templateButtonReplyMessage",
    "interactiveResponseMessage",
}
TIPO_AUDIO = "audioMessage"


def _texto_del_mensaje(mensaje: dict) -> str:
    if "conversation" in mensaje:
        return mensaje["conversation"]
    if "extendedTextMessage" in mensaje:
        return mensaje["extendedTextMessage"].get("text", "")

    # Botón pulsado: se usa el id porque es el que entiende recordatorios.py
    # ("confirmar:12" / "no_asistira:12" / "reprogramar:12").
    boton = mensaje.get("buttonsResponseMessage") or {}
    if boton:
        return boton.get("selectedButtonId") or boton.get("selectedDisplayText", "")

    lista = mensaje.get("listResponseMessage") or {}
    if lista:
        return (lista.get("singleSelectReply") or {}).get(
            "selectedRowId"
        ) or lista.get("title", "")

    plantilla = mensaje.get("templateButtonReplyMessage") or {}
    if plantilla:
        return plantilla.get("selectedId") or plantilla.get("selectedDisplayText", "")

    interactivo = mensaje.get("interactiveResponseMessage") or {}
    if interactivo:
        flujo = interactivo.get("nativeFlowResponseMessage") or {}
        parametros = flujo.get("paramsJson") or ""
        if isinstance(parametros, str):
            try:
                parametros = json.loads(parametros)
            except ValueError:
                return parametros
        return (parametros or {}).get("id", "")
    return ""


def _telefono_desde_jid(jid: str) -> str:
    return "+" + jid.split("@", 1)[0]


def _jid_del_contacto(clave: dict) -> str:
    """WhatsApp puede entregar el chat como @lid (linked ID); el teléfono real
    viene en remoteJidAlt. Se prefiere ese JID para guardar y responder."""
    jid = clave.get("remoteJid", "")
    if jid.endswith("@lid"):
        alterno = clave.get("remoteJidAlt", "")
        if alterno.endswith("@s.whatsapp.net"):
            return alterno
    return jid


def _es_numero_admin(telefono: str) -> bool:
    """True si el remitente es uno de los números configurados como administrador.

    Esos números son de uso humano: si escriben, el agente se pausa. Para que el
    agente vuelva a responder hay que reactivarlo manualmente desde el admin.
    """
    digitos = "".join(c for c in telefono if c.isdigit())
    if not digitos:
        return False
    crudos = (getattr(settings, "ADMIN_WHATSAPP", "") or "").split(",")
    return any("".join(c for c in numero if c.isdigit()) == digitos for numero in crudos)


class WebhookEvolutionView(APIView):
    """
    Recibe eventos de Evolution API. Responde 200 rápido y deja el trabajo a Celery,
    porque Evolution tiene timeouts y reintenta si no recibe respuesta a tiempo.

    La autenticación es el secreto en la ruta (EVOLUTION_WEBHOOK_SECRET): Evolution v2
    no firma los webhooks en la versión fijada.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request, secreto):
        esperado = settings.EVOLUTION_WEBHOOK_SECRET
        if not esperado or not hmac.compare_digest(secreto, esperado):
            return Response(status=status.HTTP_404_NOT_FOUND)  # no revelar que la ruta existe

        # Evolution envía eventos de sincronización histórica que pueden superar
        # DATA_UPLOAD_MAX_MEMORY_SIZE (2,5 MB por defecto) y Django los rechaza con
        # 400 antes de llegar aquí, haciendo que Evolution reintente en bucle.
        # Solo interesan los mensajes, así que un cuerpo enorme se descarta con 200.
        limite = getattr(settings, "DATA_UPLOAD_MAX_MEMORY_SIZE", 2_621_440)
        largo = int(request.META.get("CONTENT_LENGTH") or 0)
        if largo > limite:
            logger.info("Webhook de Evolution ignorado por tamaño (%s bytes)", largo)
            return Response(status=status.HTTP_200_OK)

        datos = request.data or {}
        evento = str(datos.get("event", "")).lower()
        if evento not in EVENTOS_MENSAJE:
            return Response(status=status.HTTP_200_OK)

        mensaje_data = datos.get("data") or {}
        clave = mensaje_data.get("key") or {}

        # Solo chats 1 a 1. Grupos y difusiones se ignoran.
        jid = _jid_del_contacto(clave)
        if not jid.endswith("@s.whatsapp.net"):
            return Response(status=status.HTTP_200_OK)

        wa_id = clave.get("id")
        from_me = bool(clave.get("fromMe"))
        mensaje = mensaje_data.get("message") or {}
        tipo_wa = mensaje_data.get("messageType", "")

        if tipo_wa in TIPOS_TEXTO:
            tipo, texto = MensajeWhatsApp.Tipo.TEXTO, _texto_del_mensaje(mensaje)
        elif tipo_wa == TIPO_AUDIO and not from_me:
            tipo, texto = MensajeWhatsApp.Tipo.AUDIO, ""
        else:
            # Imágenes, stickers, ubicaciones y audios de la clínica: el agente no los procesa.
            return Response(status=status.HTTP_200_OK)

        if not wa_id or (tipo == MensajeWhatsApp.Tipo.TEXTO and not texto.strip()):
            return Response(status=status.HTTP_200_OK)

        # Mensajes que Evolution acumuló mientras el proyecto estaba apagado: son
        # viejos y responderlos continuaría hilos que ya terminaron.
        motivo = vigencia.motivo_para_ignorar(
            {**mensaje_data, "date_time": mensaje_data.get("date_time") or datos.get("date_time")}
        )
        if motivo:
            logger.info("Mensaje de WhatsApp ignorado (%s): %s", motivo, wa_id)
            return Response(status=status.HTTP_200_OK)

        telefono = _telefono_desde_jid(jid)
        es_admin = _es_numero_admin(telefono)
        admin_gestionando = es_admin and disponibilidad_sesion.hay_solicitud_activa(telefono)
        # Responder a un recordatorio es una acción determinista: se atiende
        # aunque el hilo esté pausado y nunca pasa por el LLM.
        atender_recordatorio = bool(
            not es_admin
            and tipo == MensajeWhatsApp.Tipo.TEXTO
            and recordatorios.detectar_respuesta(texto)
            and recordatorios.hay_recordatorio_activo(telefono)
        )
        agente_activo = ConfiguracionAgente.esta_activo()
        try:
            with transaction.atomic():
                conversacion = ConversacionWhatsApp.objects.filter(telefono=telefono).first()

                if from_me:
                    if MensajeWhatsApp.objects.filter(wa_message_id=wa_id).exists():
                        # Eco de una respuesta del propio agente: no es una intervención humana.
                        return Response(status=status.HTTP_200_OK)
                    # En el hilo del admin los mensajes salientes no pausan el agente:
                    # solo una desactivación manual debe detenerlo. El eco del
                    # recordatorio tampoco debe pausar el hilo.
                    if (
                        conversacion is not None
                        and not es_admin
                        and not recordatorios.parece_recordatorio(texto)
                    ):
                        conversacion.agente_activo = False
                        conversacion.save(update_fields=["agente_activo", "ultima_actividad"])
                    return Response(status=status.HTTP_200_OK)

                # El admin no pausa el hilo al escribir: usa el agente para
                # gestionar atenciones externas. Solo una pausa manual lo detiene.
                if (
                    conversacion is not None
                    and not conversacion.agente_activo
                    and not atender_recordatorio
                ):
                    return Response(status=status.HTTP_200_OK)

                if conversacion is None:
                    conversacion = ConversacionWhatsApp.objects.create(
                        telefono=telefono,
                        agente_activo=True,
                    )

                registro = MensajeWhatsApp.objects.create(
                    conversacion=conversacion,
                    rol=(
                        MensajeWhatsApp.Rol.HUMANO
                        if es_admin
                        else MensajeWhatsApp.Rol.PACIENTE
                    ),
                    tipo=tipo,
                    wa_message_id=wa_id,
                    contenido_cifrado=cifrar(texto or "[audio]"),
                )
        except IntegrityError:
            # Evolution reenvió el mismo evento: ya está guardado y en cola.
            logger.info("Mensaje WhatsApp duplicado ignorado: %s", wa_id)
            return Response(status=status.HTTP_200_OK)

        if atender_recordatorio:
            tarea = procesar_recordatorio
        elif admin_gestionando:
            tarea = procesar_admin
        else:
            tarea = procesar_audio if tipo == MensajeWhatsApp.Tipo.AUDIO else procesar_texto

        # Interruptor global: con el agente apagado el mensaje se guarda para que
        # el personal lo lea en el panel, pero no se llama al LLM ni se responde.
        # La respuesta a un recordatorio es determinista (no gasta tokens), así
        # que se sigue atendiendo igual que en un hilo pausado.
        if not agente_activo and tarea is not procesar_recordatorio:
            logger.info(
                "Agente WhatsApp apagado; mensaje %s guardado sin respuesta", wa_id
            )
            return Response(status=status.HTTP_200_OK)

        # Encolar solo cuando la transacción esté confirmada, para que el worker vea el registro.
        transaction.on_commit(lambda: tarea.delay(registro.pk))
        return Response(status=status.HTTP_200_OK)
