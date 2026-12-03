from django.db.models import Q
from rest_framework.exceptions import ValidationError
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from users.permisos import LecturaTodosEscrituraAdmin, es_admin, filtrar_por_sede

from suscripciones.acceso import validar_activar_sede, validar_limite_sede
from suscripciones.services import organizacion_de

from .horarios import copiar_horarios
from .models import Feriado, HorarioSede, LugarExterno, Sede
from .serializers import (
    FeriadoSerializer,
    HorarioSedeSerializer,
    LugarExternoSerializer,
    SedeSerializer,
)


class SedeViewSet(viewsets.ModelViewSet):
    """
    Sedes de la clínica. Todos ven las sedes a las que tienen acceso; solo el admin
    crea o edita. No se borran: se desactivan.
    """

    serializer_class = SedeSerializer
    permission_classes = [LecturaTodosEscrituraAdmin]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self):
        user = self.request.user
        if not es_admin(user):
            return user.sedes.filter(activa=True)
        qs = Sede.objects.all()
        activa = self.request.query_params.get("activa", "todas")
        if activa == "true":
            qs = qs.filter(activa=True)
        elif activa == "false":
            qs = qs.filter(activa=False)
        return qs

    def perform_create(self, serializer):
        organizacion = organizacion_de(self.request.user)
        if organizacion is not None and serializer.validated_data.get("activa", True):
            error = validar_limite_sede(organizacion, self.request.user)
            if error:
                raise ValidationError({"detail": error})
        serializer.save()

    def perform_update(self, serializer):
        organizacion = organizacion_de(self.request.user)
        if organizacion is not None and serializer.validated_data.get("activa"):
            error = validar_activar_sede(
                organizacion, serializer.instance, self.request.user
            )
            if error:
                raise ValidationError({"detail": error})
        serializer.save()


class LugarExternoViewSet(viewsets.ModelViewSet):
    """Clínicas o lugares externos donde el doctor realiza visitas."""

    serializer_class = LugarExternoSerializer
    permission_classes = [LecturaTodosEscrituraAdmin]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self):
        qs = LugarExterno.objects.all()
        if not es_admin(self.request.user):
            return qs.filter(activo=True)
        activo = self.request.query_params.get("activo", "todos")
        if activo == "true":
            qs = qs.filter(activo=True)
        elif activo == "false":
            qs = qs.filter(activo=False)
        return qs


class HorarioSedeViewSet(viewsets.ModelViewSet):
    """Turnos semanales de cada sede. Lectura para todos; cambios solo admin."""

    serializer_class = HorarioSedeSerializer
    permission_classes = [LecturaTodosEscrituraAdmin]
    pagination_class = None

    def get_queryset(self):
        qs = HorarioSede.objects.select_related("sede")
        qs = filtrar_por_sede(qs, self.request.user, campo_sede="sede")
        sede = self.request.query_params.get("sede", "")
        if sede.isdigit():
            qs = qs.filter(sede_id=int(sede))
        return qs

    @action(detail=False, methods=["post"], url_path="copiar")
    def copiar(self, request):
        """
        Copia los turnos de una sede a otras.

        Body: ``{"origen": 1, "destinos": [2, 3], "reemplazar": false}``.
        Si el destino ya tiene horarios y ``reemplazar`` es false, se omite.
        """
        origen_id = request.data.get("origen")
        destinos = request.data.get("destinos") or []
        if not str(origen_id or "").isdigit():
            return Response(
                {"origen": "Indica la sede de origen."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not isinstance(destinos, list) or not destinos:
            return Response(
                {"destinos": "Selecciona al menos una sede de destino."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        origen = Sede.objects.filter(pk=int(origen_id)).first()
        if origen is None:
            return Response(
                {"origen": "La sede de origen no existe."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            resultado = copiar_horarios(
                origen, destinos, reemplazar=bool(request.data.get("reemplazar"))
            )
        except (TypeError, ValueError) as error:
            return Response(
                {"destinos": str(error)}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response(resultado)


class FeriadoViewSet(viewsets.ModelViewSet):
    """
    Feriados por sede (o para todas con `sede` vacía). Lectura para todos;
    cambios solo admin. Los feriados globales los ve cualquier usuario.
    """

    serializer_class = FeriadoSerializer
    permission_classes = [LecturaTodosEscrituraAdmin]
    pagination_class = None

    def get_queryset(self):
        qs = Feriado.objects.select_related("sede")
        user = self.request.user
        if not es_admin(user):
            if not (user and user.is_authenticated):
                return qs.none()
            qs = qs.filter(Q(sede__in=user.sedes.all()) | Q(sede__isnull=True))
        sede = self.request.query_params.get("sede", "")
        if sede.isdigit():
            qs = qs.filter(Q(sede_id=int(sede)) | Q(sede__isnull=True))
        return qs
