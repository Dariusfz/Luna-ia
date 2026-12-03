from django.utils import timezone
from rest_framework import serializers

from sedes.models import Sede

from .models import FacturaSuscripcion, Plan, Suscripcion
from .modulos import detalle_modulos


class PlanSerializer(serializers.ModelSerializer):
    precio_mensual = serializers.DecimalField(max_digits=10, decimal_places=2)
    precio_anual = serializers.DecimalField(max_digits=10, decimal_places=2)
    modulos = serializers.ListField(child=serializers.CharField(), read_only=True)
    modulos_detalle = serializers.SerializerMethodField()

    class Meta:
        model = Plan
        fields = [
            "id",
            "codigo",
            "nombre",
            "descripcion",
            "precio_mensual",
            "precio_anual",
            "moneda",
            "limite_sedes",
            "limite_usuarios",
            "limite_tokens_llm",
            "limite_almacenamiento_gb",
            "caracteristicas",
            "modulos",
            "modulos_detalle",
            "orden",
        ]

    def get_modulos_detalle(self, obj) -> list[dict]:
        return detalle_modulos(obj.modulos or [])


class SuscripcionSerializer(serializers.ModelSerializer):
    organizacion_nombre = serializers.CharField(
        source="organizacion.nombre", read_only=True
    )
    plan = PlanSerializer(read_only=True)
    estado_nombre = serializers.CharField(source="get_estado_display", read_only=True)
    estado_efectivo = serializers.CharField(read_only=True)
    acceso_permitido = serializers.BooleanField(read_only=True)
    dias_restantes = serializers.IntegerField(read_only=True, allow_null=True)
    ciclo_actual = serializers.CharField(read_only=True)
    puede_cambiar = serializers.BooleanField(read_only=True)

    class Meta:
        model = Suscripcion
        fields = [
            "id",
            "organizacion_nombre",
            "plan",
            "estado",
            "estado_nombre",
            "estado_efectivo",
            "acceso_permitido",
            "dias_restantes",
            "ciclo_actual",
            "puede_cambiar",
            "periodo_inicio",
            "periodo_fin",
            "prueba_hasta",
            "cancelar_al_final",
            "pasarela",
            "tarjeta_marca",
            "tarjeta_ultimos4",
            "tarjeta_expira",
            "actualizada",
        ]


class FacturaSuscripcionSerializer(serializers.ModelSerializer):
    estado_nombre = serializers.CharField(source="get_estado_display", read_only=True)

    class Meta:
        model = FacturaSuscripcion
        fields = [
            "id",
            "numero",
            "periodo_inicio",
            "periodo_fin",
            "subtotal",
            "impuesto",
            "total",
            "moneda",
            "estado",
            "estado_nombre",
            "url_pdf",
            "creada",
        ]


class CheckoutSerializer(serializers.Serializer):
    plan = serializers.PrimaryKeyRelatedField(
        queryset=Plan.objects.filter(activo=True)
    )
    ciclo = serializers.ChoiceField(choices=Plan.Ciclo.choices)

    def validate_plan(self, plan):
        if plan.precio_mensual <= 0 and plan.precio_anual <= 0:
            raise serializers.ValidationError("El plan no tiene precio configurado.")
        return plan


class CambioPlanSerializer(CheckoutSerializer):
    sedes_conservar = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Sede.objects.filter(activa=True),
        required=False,
        help_text="Sedes que se mantienen activas al bajar de plan.",
    )


class ActivacionManualSerializer(serializers.Serializer):
    plan = serializers.PrimaryKeyRelatedField(queryset=Plan.objects.all())
    ciclo = serializers.ChoiceField(choices=Plan.Ciclo.choices)
    dias = serializers.IntegerField(min_value=1, max_value=730, required=False)
    nota = serializers.CharField(max_length=200, required=False, allow_blank=True)

    def validate(self, data):
        plan = data["plan"]
        if plan.price_externo(data["ciclo"]) == "" and plan.precio(data["ciclo"]) <= 0:
            raise serializers.ValidationError(
                "El plan no tiene precio para este ciclo."
            )
        return data
