import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone
from simple_history.models import HistoricalRecords

from .modulos import MODULOS_TODOS


class Plan(models.Model):
    """Plan comercial del SaaS. Los precios se cobran en USD vía la pasarela."""

    class Ciclo(models.TextChoices):
        MENSUAL = "mensual", "Mensual"
        ANUAL = "anual", "Anual"

    codigo = models.SlugField(max_length=40, unique=True)
    nombre = models.CharField(max_length=100)
    descripcion = models.CharField(max_length=255, blank=True)
    precio_mensual = models.DecimalField(
        max_digits=10, decimal_places=2, help_text="Precio mensual en la moneda del plan"
    )
    precio_anual = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text="Precio anual (se cobra una vez al año)",
    )
    moneda = models.CharField(max_length=3, default="USD")
    limite_sedes = models.PositiveSmallIntegerField(
        default=1, help_text="Sedes incluidas. 0 = sin límite."
    )
    limite_usuarios = models.PositiveSmallIntegerField(
        default=5, help_text="Usuarios incluidos. 0 = sin límite."
    )
    limite_tokens_llm = models.PositiveBigIntegerField(
        default=0, help_text="Tokens de IA incluidos por mes. 0 = sin límite."
    )
    limite_almacenamiento_gb = models.PositiveIntegerField(
        default=0,
        help_text="GB de documentos clínicos incluidos. 0 = sin límite.",
    )
    caracteristicas = models.JSONField(
        default=list, blank=True, help_text="Lista de textos para mostrar en el frontend"
    )
    modulos = models.JSONField(
        default=list,
        blank=True,
        help_text="Códigos de módulos habilitados. Ver suscripciones/modulos.py.",
    )
    producto_externo_id = models.CharField(
        max_length=80, blank=True, help_text="ID del producto en la pasarela (pro_...)"
    )
    price_externo_mensual = models.CharField(
        max_length=80, blank=True, help_text="ID del precio mensual en la pasarela"
    )
    price_externo_anual = models.CharField(
        max_length=80, blank=True, help_text="ID del precio anual en la pasarela"
    )
    activo = models.BooleanField(default=True)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["orden", "precio_mensual"]
        verbose_name = "plan"
        verbose_name_plural = "planes"

    def __str__(self):
        return self.nombre

    def precio(self, ciclo: str) -> Decimal:
        return self.precio_anual if ciclo == self.Ciclo.ANUAL else self.precio_mensual

    def price_externo(self, ciclo: str) -> str:
        if ciclo == self.Ciclo.ANUAL:
            return self.price_externo_anual
        return self.price_externo_mensual


class Suscripcion(models.Model):
    """Estado de la suscripción de una organización (hoy una sola clínica)."""

    class Estado(models.TextChoices):
        PRUEBA = "prueba", "Prueba"
        ACTIVA = "activa", "Activa"
        MOROSA = "morosa", "Morosa"
        VENCIDA = "vencida", "Vencida"
        CANCELADA = "cancelada", "Cancelada"

    organizacion = models.OneToOneField(
        "sedes.Organizacion",
        on_delete=models.CASCADE,
        related_name="suscripcion",
    )
    plan = models.ForeignKey(
        Plan,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="suscripciones",
    )
    estado = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.PRUEBA
    )
    periodo_inicio = models.DateField(null=True, blank=True)
    periodo_fin = models.DateField(null=True, blank=True)
    prueba_hasta = models.DateField(null=True, blank=True)
    cancelar_al_final = models.BooleanField(
        default=False, help_text="La suscripción sigue activa hasta el fin del periodo pagado"
    )
    pasarela = models.CharField(max_length=30, blank=True)
    cliente_externo_id = models.CharField(max_length=80, blank=True)
    suscripcion_externa_id = models.CharField(max_length=80, blank=True)
    price_externo_id = models.CharField(max_length=80, blank=True)
    tarjeta_marca = models.CharField(max_length=30, blank=True)
    tarjeta_ultimos4 = models.CharField(max_length=4, blank=True)
    tarjeta_expira = models.CharField(max_length=7, blank=True)
    # Candado anti doble cobro: transacción creada y aún sin webhook.
    checkout_pendiente_id = models.CharField(max_length=80, blank=True)
    checkout_pendiente_en = models.DateTimeField(null=True, blank=True)
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)

    history = HistoricalRecords()

    class Meta:
        verbose_name = "suscripción"
        verbose_name_plural = "suscripciones"

    def __str__(self):
        return f"{self.organizacion} · {self.get_estado_display()}"

    @property
    def estado_efectivo(self) -> str:
        """Estado real teniendo en cuenta fechas y periodo de gracia."""
        hoy = timezone.localdate()
        if self.estado == self.Estado.PRUEBA:
            if self.prueba_hasta and self.prueba_hasta < hoy:
                return self.Estado.VENCIDA
            return self.Estado.PRUEBA
        if self.estado == self.Estado.MOROSA:
            if self.periodo_fin:
                limite = self.periodo_fin + timedelta(
                    days=settings.SUSCRIPCION_DIAS_GRACIA
                )
                if hoy > limite:
                    return self.Estado.VENCIDA
            return self.Estado.MOROSA
        if self.estado == self.Estado.ACTIVA:
            if self.periodo_fin and self.periodo_fin < hoy:
                return self.Estado.VENCIDA
            return self.Estado.ACTIVA
        return self.estado

    @property
    def acceso_permitido(self) -> bool:
        hoy = timezone.localdate()
        if self.estado == self.Estado.CANCELADA:
            return bool(self.periodo_fin and self.periodo_fin >= hoy)
        return self.estado_efectivo in (
            self.Estado.PRUEBA,
            self.Estado.ACTIVA,
            self.Estado.MOROSA,
        )

    @property
    def dias_restantes(self) -> int | None:
        if self.estado == self.Estado.PRUEBA:
            if not self.prueba_hasta:
                return None
            return (self.prueba_hasta - timezone.localdate()).days
        if self.estado == self.Estado.MOROSA and self.periodo_fin:
            limite = self.periodo_fin + timedelta(days=settings.SUSCRIPCION_DIAS_GRACIA)
            return (limite - timezone.localdate()).days
        if self.periodo_fin:
            return (self.periodo_fin - timezone.localdate()).days
        return None

    @property
    def modulos_habilitados(self) -> list[str]:
        """Módulos del plan. Sin plan (prueba interna) se habilitan todos."""
        if self.plan is None:
            return list(MODULOS_TODOS)
        permitidos = set(self.plan.modulos or [])
        return [modulo for modulo in MODULOS_TODOS if modulo in permitidos]

    def puede_usar(self, modulo: str) -> bool:
        return modulo in self.modulos_habilitados

    @property
    def limite_sedes(self) -> int:
        return self.plan.limite_sedes if self.plan else 0

    @property
    def limite_usuarios(self) -> int:
        return self.plan.limite_usuarios if self.plan else 0

    @property
    def ciclo_actual(self) -> str:
        if not self.plan or not self.price_externo_id:
            return ""
        if self.price_externo_id == self.plan.price_externo_mensual:
            return Plan.Ciclo.MENSUAL
        if self.price_externo_id == self.plan.price_externo_anual:
            return Plan.Ciclo.ANUAL
        return ""

    @property
    def puede_cambiar(self) -> bool:
        """Con suscripción externa vigente (o demo manual) se cambia de plan."""
        if self.pasarela == "manual":
            return True
        return bool(self.suscripcion_externa_id) and self.estado in (
            self.Estado.ACTIVA,
            self.Estado.PRUEBA,
            self.Estado.MOROSA,
        )

    def aplicar_plan(self, plan: Plan | None):
        """Copia los límites del plan a la organización."""
        self.plan = plan
        if plan is None:
            return
        organizacion = self.organizacion
        organizacion.limite_tokens_llm_mensual = plan.limite_tokens_llm
        organizacion.save(update_fields=["limite_tokens_llm_mensual"])


class EventoPasarela(models.Model):
    """Webhook recibido de la pasarela. El `evento_id` único da idempotencia."""

    proveedor = models.CharField(max_length=30)
    evento_id = models.CharField(max_length=120, unique=True)
    tipo = models.CharField(max_length=60, blank=True)
    payload = models.JSONField(default=dict)
    procesado_en = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado"]
        verbose_name = "evento de pasarela"
        verbose_name_plural = "eventos de pasarela"

    def __str__(self):
        return f"{self.proveedor} · {self.tipo or self.evento_id}"


class FacturaSuscripcion(models.Model):
    """Factura emitida por la pasarela (Paddle es merchant of record)."""

    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        PAGADA = "pagada", "Pagada"
        FALLIDA = "fallida", "Fallida"
        REEMBOLSADA = "reembolsada", "Reembolsada"

    numero = models.CharField(max_length=40, unique=True)
    suscripcion = models.ForeignKey(
        Suscripcion, on_delete=models.CASCADE, related_name="facturas"
    )
    periodo_inicio = models.DateField(null=True, blank=True)
    periodo_fin = models.DateField(null=True, blank=True)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    impuesto = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    moneda = models.CharField(max_length=3, default="USD")
    estado = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.PENDIENTE
    )
    externa_id = models.CharField(max_length=80, unique=True)
    url_pdf = models.CharField(max_length=500, blank=True)
    creada = models.DateTimeField(auto_now_add=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ["-creada"]
        verbose_name = "factura de suscripción"
        verbose_name_plural = "facturas de suscripción"

    def __str__(self):
        return f"{self.numero} · {self.total} {self.moneda}"

    def save(self, *args, **kwargs):
        temporal = not self.numero
        if temporal:
            # Valor único temporal para cumplir la restricción antes de conocer el PK.
            self.numero = f"TMP-{uuid.uuid4().hex[:12]}"
        super().save(*args, **kwargs)
        if temporal:
            self.numero = f"F-{self.pk:06d}"
            super().save(update_fields=["numero"])
