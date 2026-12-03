from django.contrib import admin

from .models import (
    ConfiguracionAgente,
    ConsumoLLM,
    ConversacionWhatsApp,
    MensajeWhatsApp,
    RecordatorioCita,
    SolicitudDisponibilidad,
    TokenServicio,
)


@admin.register(ConfiguracionAgente)
class ConfiguracionAgenteAdmin(admin.ModelAdmin):
    """Interruptor global: apagarlo detiene al agente en todos los hilos."""

    list_display = ["activo", "motivo", "actualizado", "actualizado_por"]

    def has_add_permission(self, request):
        # Es una fila única; se crea con la migración.
        return not ConfiguracionAgente.objects.exists()


@admin.register(TokenServicio)
class TokenServicioAdmin(admin.ModelAdmin):
    list_display = ["nombre", "activo", "creado", "ultimo_uso"]
    list_filter = ["activo"]
    readonly_fields = ["token_hash", "creado", "ultimo_uso"]
    # El hash no se edita a mano; para revocar se desmarca "activo".
    exclude = ["token_hash"]


@admin.register(ConversacionWhatsApp)
class ConversacionWhatsAppAdmin(admin.ModelAdmin):
    list_display = ["telefono", "paciente", "sede", "estado", "agente_activo", "ultima_actividad"]
    list_filter = ["estado", "agente_activo"]
    search_fields = ["telefono"]
    actions = ["pausar_agente", "reactivar_agente"]

    @admin.action(description="Pausar el agente (responde una persona)")
    def pausar_agente(self, request, queryset):
        queryset.update(agente_activo=False)

    @admin.action(description="Reactivar el agente en estos hilos")
    def reactivar_agente(self, request, queryset):
        queryset.update(agente_activo=True)


@admin.register(MensajeWhatsApp)
class MensajeWhatsAppAdmin(admin.ModelAdmin):
    # El contenido está cifrado: el admin solo muestra metadatos.
    list_display = ["conversacion", "rol", "tipo", "creado"]
    list_filter = ["rol", "tipo"]
    exclude = ["contenido_cifrado"]


@admin.register(SolicitudDisponibilidad)
class SolicitudDisponibilidadAdmin(admin.ModelAdmin):
    list_display = [
        "id", "conversacion", "tipo_trabajo", "sede", "doctor", "estado", "creada",
    ]
    list_filter = ["estado", "sede", "tipo_trabajo"]
    search_fields = ["conversacion__telefono", "paciente__nombres", "paciente__apellidos"]
    readonly_fields = ["creada", "actualizada"]


@admin.register(RecordatorioCita)
class RecordatorioCitaAdmin(admin.ModelAdmin):
    list_display = [
        "atencion", "fecha_cita", "telefono", "estado", "enviado",
        "respondido", "respuesta_enviada",
    ]
    list_filter = ["estado", "fecha_cita"]
    search_fields = [
        "telefono", "atencion__paciente__nombres", "atencion__paciente__apellidos",
    ]
    readonly_fields = ["creado", "actualizado", "enviado", "respondido"]
    date_hierarchy = "fecha_cita"


@admin.register(ConsumoLLM)
class ConsumoLLMAdmin(admin.ModelAdmin):
    list_display = [
        "creado", "organizacion", "origen", "modelo",
        "tokens_entrada", "tokens_salida", "tokens_total", "costo_estimado",
    ]
    list_filter = ["origen", "organizacion", "modelo"]
    search_fields = ["referencia", "modelo"]
    date_hierarchy = "creado"
    readonly_fields = [
        "organizacion", "origen", "modelo", "tokens_entrada", "tokens_salida",
        "tokens_total", "costo_estimado", "referencia", "creado",
    ]
