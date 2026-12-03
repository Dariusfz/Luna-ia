from django import forms
from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .modulos import MODULOS
from .models import EventoPasarela, FacturaSuscripcion, Plan, Suscripcion


class PlanAdminForm(forms.ModelForm):
    modulos = forms.MultipleChoiceField(
        choices=[(codigo, datos["nombre"]) for codigo, datos in MODULOS.items()],
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="Módulos incluidos",
    )

    class Meta:
        model = Plan
        fields = "__all__"

    def clean_modulos(self):
        return list(self.cleaned_data.get("modulos") or [])


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    form = PlanAdminForm
    list_display = (
        "nombre",
        "codigo",
        "precio_mensual",
        "precio_anual",
        "moneda",
        "limite_sedes",
        "limite_usuarios",
        "limite_almacenamiento_gb",
        "activo",
        "orden",
    )
    list_filter = ("activo", "moneda")
    search_fields = ("nombre", "codigo")
    prepopulated_fields = {"codigo": ("nombre",)}
    fieldsets = (
        (None, {"fields": ("codigo", "nombre", "descripcion", "orden", "activo")}),
        ("Precios", {"fields": ("precio_mensual", "precio_anual", "moneda")}),
        (
            "Límites",
            {
                "fields": (
                    "limite_sedes",
                    "limite_usuarios",
                    "limite_tokens_llm",
                    "limite_almacenamiento_gb",
                )
            },
        ),
        (
            "Módulos incluidos",
            {
                "fields": ("modulos",),
                "description": "Solo estos módulos aparecen y responden en la API.",
            },
        ),
        ("Presentación", {"fields": ("caracteristicas",)}),
        (
            "Pasarela (Paddle)",
            {
                "fields": (
                    "producto_externo_id",
                    "price_externo_mensual",
                    "price_externo_anual",
                ),
                "description": "IDs `pro_...` / `pri_...` creados en Paddle. El comando `crear_catalogo_paddle` los rellena.",
            },
        ),
    )


@admin.register(Suscripcion)
class SuscripcionAdmin(SimpleHistoryAdmin):
    list_display = (
        "organizacion",
        "plan",
        "estado",
        "prueba_hasta",
        "periodo_inicio",
        "periodo_fin",
        "pasarela",
        "actualizada",
    )
    list_filter = ("estado", "plan", "pasarela")
    search_fields = ("organizacion__nombre", "cliente_externo_id", "suscripcion_externa_id")
    readonly_fields = (
        "estado_efectivo",
        "acceso_permitido",
        "dias_restantes",
        "creada",
        "actualizada",
    )
    fieldsets = (
        (None, {"fields": ("organizacion", "plan", "estado")}),
        (
            "Periodo",
            {"fields": ("prueba_hasta", "periodo_inicio", "periodo_fin", "cancelar_al_final")},
        ),
        (
            "Pasarela",
            {
                "fields": (
                    "pasarela",
                    "cliente_externo_id",
                    "suscripcion_externa_id",
                    "price_externo_id",
                )
            },
        ),
        (
            "Tarjeta (solo referencia)",
            {"fields": ("tarjeta_marca", "tarjeta_ultimos4", "tarjeta_expira")},
        ),
        (
            "Estado calculado",
            {
                "fields": (
                    "estado_efectivo",
                    "acceso_permitido",
                    "dias_restantes",
                    "creada",
                    "actualizada",
                )
            },
        ),
    )

    def estado_efectivo(self, obj):
        return obj.estado_efectivo

    def acceso_permitido(self, obj):
        return obj.acceso_permitido

    def dias_restantes(self, obj):
        return obj.dias_restantes

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if obj.plan is not None:
            obj.aplicar_plan(obj.plan)


@admin.register(FacturaSuscripcion)
class FacturaSuscripcionAdmin(SimpleHistoryAdmin):
    list_display = (
        "numero",
        "suscripcion",
        "periodo_inicio",
        "periodo_fin",
        "total",
        "moneda",
        "estado",
        "creada",
    )
    list_filter = ("estado", "moneda")
    search_fields = ("numero", "externa_id", "suscripcion__organizacion__nombre")
    readonly_fields = ("numero", "externa_id", "creada")


@admin.register(EventoPasarela)
class EventoPasarelaAdmin(admin.ModelAdmin):
    list_display = ("evento_id", "proveedor", "tipo", "procesado_en", "creado")
    list_filter = ("proveedor", "tipo")
    search_fields = ("evento_id",)
    readonly_fields = (
        "proveedor",
        "evento_id",
        "tipo",
        "payload",
        "procesado_en",
        "error",
        "creado",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
