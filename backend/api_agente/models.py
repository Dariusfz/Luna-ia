import hashlib
import secrets

from django.db import models
from django.utils import timezone

from sedes.models import Sede


class TokenServicio(models.Model):
    """
    Credencial del agente de WhatsApp. No es una sesión de usuario: solo existe el
    hash del token en BD; el valor en claro se muestra una única vez al crearlo.
    """

    nombre = models.CharField(max_length=100, unique=True)
    token_hash = models.CharField(max_length=64, unique=True)
    activo = models.BooleanField(default=True)
    creado = models.DateTimeField(auto_now_add=True)
    ultimo_uso = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "token de servicio"
        verbose_name_plural = "tokens de servicio"

    # Atributos que DRF y los permisos leen de request.user. El agente opera
    # sobre todas las sedes activas (plan §5.2).
    is_authenticated = True
    is_anonymous = False
    is_superuser = False
    is_staff = False
    rol = "agente"

    @property
    def sedes(self):
        return Sede.objects.filter(activa=True)

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @classmethod
    def crear(cls, nombre: str) -> str:
        """Crea el token y devuelve su valor en claro (único momento en que existe)."""
        token = secrets.token_urlsafe(48)
        cls.objects.create(nombre=nombre, token_hash=cls.hash_token(token))
        return token

    def registrar_uso(self):
        # update() evita disparar auto_now ni historial en cada llamada del agente.
        TokenServicio.objects.filter(pk=self.pk).update(ultimo_uso=timezone.now())

    def __str__(self):
        return f"Token de servicio: {self.nombre}"


class ConfiguracionAgente(models.Model):
    """
    Interruptor global del agente de WhatsApp (una sola fila, pk=1).

    `activo=False` detiene al agente en todas las conversaciones a la vez: los
    mensajes del paciente se siguen guardando, pero no se llama al LLM ni se
    envía ninguna respuesta automática. Sirve para atender un día a mano sin
    gastar tokens. Es independiente de `ConversacionWhatsApp.agente_activo`,
    que pausa un solo hilo.
    """

    PK = 1

    activo = models.BooleanField(
        default=True,
        help_text="Desmárcalo para que el agente no responda a nadie (atención manual).",
    )
    motivo = models.CharField(
        max_length=200,
        blank=True,
        help_text="Opcional: por qué se apagó el agente (ej. atención manual del día).",
    )
    actualizado = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(
        "users.Usuario",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Usuario que encendió o apagó el agente por última vez.",
    )

    class Meta:
        verbose_name = "configuración del agente"
        verbose_name_plural = "configuración del agente"

    def save(self, *args, **kwargs):
        # Una única fila: cualquier guardado escribe sobre pk=1.
        self.pk = self.PK
        super().save(*args, **kwargs)

    @classmethod
    def obtener(cls):
        fila, _ = cls.objects.get_or_create(pk=cls.PK)
        return fila

    @classmethod
    def esta_activo(cls) -> bool:
        """Se consulta en cada webhook y tarea; sin fila el agente está activo."""
        activo = cls.objects.filter(pk=cls.PK).values_list("activo", flat=True).first()
        return True if activo is None else activo

    def __str__(self):
        return f"Agente WhatsApp: {'encendido' if self.activo else 'apagado'}"


class ConversacionWhatsApp(models.Model):
    """Un hilo por número de WhatsApp. El paciente se identifica por el teléfono del remitente."""

    class Estado(models.TextChoices):
        INICIO = "inicio", "Inicio"
        ESPERANDO_SEDE = "esperando_sede", "Esperando sede"
        ESPERANDO_DATOS = "esperando_datos", "Esperando datos del paciente"
        ESPERANDO_CONFIRMACION = "esperando_confirmacion", "Esperando confirmación"
        ESPERANDO_DISPONIBILIDAD = "esperando_disponibilidad", "Esperando disponibilidad de la clínica"
        ESPERANDO_HORARIO = "esperando_horario", "Esperando elegir horario"
        CERRADA = "cerrada", "Cerrada"

    telefono = models.CharField(max_length=20, unique=True, help_text="E.164, ej. +50499999999")
    paciente = models.ForeignKey(
        "pacientes.Paciente",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="conversaciones_whatsapp",
    )
    sede = models.ForeignKey(
        "sedes.Sede",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="conversaciones_whatsapp",
    )
    estado = models.CharField(max_length=30, choices=Estado.choices, default=Estado.INICIO)
    # False = una persona de la clínica atiende este hilo. El agente no responde hasta reactivarlo.
    agente_activo = models.BooleanField(
        default=True,
        help_text="Desmárcalo para que una persona responda este hilo sin que el agente intervenga.",
    )
    # Borrador de la acción pendiente de confirmar (cita, paciente). Lo controla Django, no el prompt.
    borrador = models.JSONField(default=dict, blank=True)
    # Avisos de tratamientos odontológicos no disponibles ya enviados al admin.
    # Clave normalizada -> fecha ISO, para no repetir el mismo aviso.
    avisos_tratamiento = models.JSONField(default=dict, blank=True)
    creada = models.DateTimeField(auto_now_add=True)
    ultima_actividad = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ["-ultima_actividad"]

    def __str__(self):
        return self.telefono


class SolicitudDisponibilidad(models.Model):
    """
    Petición de horarios a la clínica cuando el tratamiento solo lo realiza un
    doctor por sesión. El administrador responde por WhatsApp (texto o audio) y
    el agente confirma los horarios antes de ofrecérselos al paciente.
    """

    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Esperando respuesta del administrador"
        CONFIRMANDO = "confirmando", "Horarios interpretados, esperando confirmación"
        OFRECIDA = "ofrecida", "Horarios enviados al paciente"
        ACEPTADA = "aceptada", "Aceptada por el paciente"
        RECHAZADA = "rechazada", "Rechazada o sin horarios"
        CANCELADA = "cancelada", "Cancelada"

    conversacion = models.ForeignKey(
        ConversacionWhatsApp,
        on_delete=models.CASCADE,
        related_name="solicitudes_disponibilidad",
    )
    paciente = models.ForeignKey(
        "pacientes.Paciente",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="solicitudes_disponibilidad",
    )
    sede = models.ForeignKey(
        "sedes.Sede",
        on_delete=models.PROTECT,
        related_name="solicitudes_disponibilidad",
    )
    tipo_trabajo = models.ForeignKey(
        "servicios.TipoTrabajo",
        on_delete=models.PROTECT,
        related_name="solicitudes_disponibilidad",
    )
    doctor = models.ForeignKey(
        "users.Doctor",
        on_delete=models.PROTECT,
        related_name="solicitudes_disponibilidad",
    )
    fecha_deseada = models.DateField(null=True, blank=True)
    hora_deseada = models.TimeField(null=True, blank=True)
    estado = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.PENDIENTE
    )
    # [{"doctor_id": 1, "fecha": "2026-12-02", "hora_inicio": "10:00", "hora_fin": "10:20"}]
    opciones = models.JSONField(default=list, blank=True)
    # Último texto del administrador (transcripción incluida) para auditoría y confirmación.
    texto_admin = models.TextField(blank=True)
    admin_telefono = models.CharField(max_length=20, blank=True)
    atencion = models.ForeignKey(
        "agenda.Atencion",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="solicitudes_disponibilidad",
    )
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-creada"]
        verbose_name = "solicitud de disponibilidad"
        verbose_name_plural = "solicitudes de disponibilidad"

    def __str__(self):
        return f"Solicitud #{self.pk} ({self.tipo_trabajo}) - {self.get_estado_display()}"


class RecordatorioCita(models.Model):
    """
    Recordatorio de una cita enviado por WhatsApp (ver recordatorios.py).

    n8n solo dispara el envío a la hora programada; el texto, el envío por
    Evolution, el control de duplicados y la interpretación de la respuesta
    viven en Django. La cita puede reprogramarse: el recordatorio guarda la
    fecha para la que se envió y no se reutiliza para otra fecha.
    """

    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente de enviar"
        ENVIANDO = "enviando", "Enviando"
        ENVIADO = "enviado", "Enviado"
        CONFIRMADO = "confirmado", "Paciente confirmó"
        NO_ASISTIRA = "no_asistira", "Paciente no asistirá"
        REPROGRAMAR = "reprogramar", "Paciente quiere reprogramar"
        ERROR = "error", "Error de envío"

    # Estados en los que ya no se vuelve a enviar el recordatorio.
    ESTADOS_FINALES = {
        Estado.ENVIADO,
        Estado.CONFIRMADO,
        Estado.NO_ASISTIRA,
        Estado.REPROGRAMAR,
    }

    atencion = models.ForeignKey(
        "agenda.Atencion",
        on_delete=models.CASCADE,
        related_name="recordatorios",
    )
    fecha_cita = models.DateField(help_text="Fecha de la cita para la que se envió.")
    telefono = models.CharField(max_length=20, blank=True, help_text="E.164 del paciente.")
    mensaje = models.TextField(blank=True, help_text="Texto exacto enviado por WhatsApp.")
    estado = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.PENDIENTE
    )
    wa_message_id = models.CharField(max_length=255, blank=True)
    enviado = models.DateTimeField(null=True, blank=True)
    respuesta = models.TextField(blank=True, help_text="Lo que respondió el paciente.")
    respondido = models.DateTimeField(null=True, blank=True)
    respuesta_enviada = models.BooleanField(
        default=False,
        help_text="La confirmación ya se le envió al paciente (evita duplicarla al reintentar).",
    )
    intentos = models.PositiveSmallIntegerField(default=0)
    ultimo_error = models.CharField(max_length=255, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-fecha_cita", "atencion__hora_inicio"]
        verbose_name = "recordatorio de cita"
        verbose_name_plural = "recordatorios de cita"
        constraints = [
            models.UniqueConstraint(
                fields=["atencion", "fecha_cita"],
                name="recordatorio_cita_unico_por_dia",
            )
        ]
        indexes = [
            models.Index(fields=["telefono", "estado"]),
            models.Index(fields=["fecha_cita", "estado"]),
        ]

    def __str__(self):
        return f"{self.atencion} - {self.get_estado_display()}"


class ConsumoLLM(models.Model):
    """Uso de tokens del LLM por organización, canal y mes."""

    class Origen(models.TextChoices):
        AGENTE = "agente", "Agente WhatsApp"
        ASISTENTE = "asistente", "Asistente interno"
        ADMIN = "admin", "Disponibilidad de admin"
        OTRO = "otro", "Otro"

    organizacion = models.ForeignKey(
        "sedes.Organizacion",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="consumos_llm",
    )
    origen = models.CharField(
        max_length=20, choices=Origen.choices, default=Origen.OTRO, db_index=True
    )
    modelo = models.CharField(max_length=100, blank=True)
    tokens_entrada = models.PositiveBigIntegerField(default=0)
    tokens_salida = models.PositiveBigIntegerField(default=0)
    tokens_total = models.PositiveBigIntegerField(default=0)
    costo_estimado = models.DecimalField(
        max_digits=12,
        decimal_places=6,
        default=0,
        help_text="Costo estimado en la moneda configurada (por defecto USD).",
    )
    referencia = models.CharField(max_length=120, blank=True)
    creado = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-creado"]
        indexes = [
            models.Index(
                fields=["organizacion", "creado"], name="consumo_org_fecha_idx"
            )
        ]
        verbose_name = "consumo de LLM"
        verbose_name_plural = "consumos de LLM"

    def __str__(self):
        return f"{self.organizacion or 'sin organización'} - {self.tokens_total} tokens"


class MensajeWhatsApp(models.Model):
    """Mensaje de una conversación. El contenido se guarda cifrado (ver cifrado.py)."""

    class Rol(models.TextChoices):
        PACIENTE = "paciente", "Paciente"
        AGENTE = "agente", "Agente"
        HUMANO = "humano", "Personal de la clínica"
        SISTEMA = "sistema", "Sistema"

    class Tipo(models.TextChoices):
        TEXTO = "texto", "Texto"
        AUDIO = "audio", "Audio transcrito"

    conversacion = models.ForeignKey(
        ConversacionWhatsApp, on_delete=models.CASCADE, related_name="mensajes"
    )
    rol = models.CharField(max_length=20, choices=Rol.choices)
    tipo = models.CharField(max_length=10, choices=Tipo.choices, default=Tipo.TEXTO)
    # Id del mensaje en WhatsApp. Único: evita procesar dos veces un webhook reenviado.
    wa_message_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    contenido_cifrado = models.BinaryField()
    creado = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["creado"]

    def __str__(self):
        return f"{self.get_rol_display()} ({self.conversacion})"
