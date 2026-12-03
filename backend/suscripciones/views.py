from django.conf import settings
from rest_framework import status, viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from users.permisos import EsAdmin, es_admin

from .acceso import resumen_acceso
from .models import FacturaSuscripcion, Plan, Suscripcion
from .pasarelas.base import PasarelaError, WebhookInvalido
from .serializers import (
    ActivacionManualSerializer,
    CambioPlanSerializer,
    CheckoutSerializer,
    FacturaSuscripcionSerializer,
    PlanSerializer,
    SuscripcionSerializer,
)
from .services import (
    CambioDePlanRequerido,
    CheckoutEnCurso,
    LimitesExcedidos,
    activar_manual,
    cambiar_plan,
    iniciar_checkout,
    organizacion_de,
    obtener_suscripcion,
    previsualizar_cambio,
    procesar_webhook,
    saldo_credito,
)


class PlanViewSet(viewsets.ReadOnlyModelViewSet):
    """Planes comerciales disponibles."""

    serializer_class = PlanSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None
    queryset = Plan.objects.filter(activo=True)


def _suscripcion_actual(request) -> Suscripcion | None:
    organizacion = organizacion_de(request.user)
    if organizacion is None:
        return None
    return obtener_suscripcion(organizacion)


class SuscripcionActualView(APIView):
    """Estado de la suscripción de la organización del usuario."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        suscripcion = _suscripcion_actual(request)
        if suscripcion is None:
            return Response(
                {"detail": "No hay una organización configurada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(SuscripcionSerializer(suscripcion).data)


class AccesoView(APIView):
    """Módulos, límites y uso actual para pintar el menú y bloquear acciones."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        organizacion = organizacion_de(request.user)
        if organizacion is None:
            return Response(
                {"detail": "No hay una organización configurada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(resumen_acceso(organizacion, request.user))


class CheckoutView(APIView):
    """Crea la sesión de pago en la pasarela y devuelve la URL."""

    permission_classes = [EsAdmin]

    def post(self, request):
        datos = CheckoutSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        suscripcion = _suscripcion_actual(request)
        if suscripcion is None:
            return Response(
                {"detail": "No hay una organización configurada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            resultado = iniciar_checkout(
                suscripcion.organizacion,
                datos.validated_data["plan"],
                datos.validated_data["ciclo"],
            )
        except CambioDePlanRequerido as exc:
            return Response(
                {"detail": str(exc), "codigo": "cambio_plan_requerido"},
                status=status.HTTP_409_CONFLICT,
            )
        except CheckoutEnCurso as exc:
            return Response(
                {"detail": str(exc), "codigo": "checkout_en_curso"},
                status=status.HTTP_409_CONFLICT,
            )
        except PasarelaError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        if resultado["manual"]:
            return Response(
                {
                    "url": None,
                    "manual": True,
                    "detail": (
                        "La pasarela está en modo manual. Un administrador debe "
                        "activar la suscripción desde el panel."
                    ),
                }
            )
        return Response({"url": resultado["url"], "manual": False})


class PrevisualizarCambioView(APIView):
    """Muestra el prorrateo antes de confirmar un cambio de plan."""

    permission_classes = [EsAdmin]

    def post(self, request):
        datos = CambioPlanSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        suscripcion = _suscripcion_actual(request)
        if suscripcion is None:
            return Response(
                {"detail": "No hay una organización configurada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            vista = previsualizar_cambio(
                suscripcion.organizacion,
                datos.validated_data["plan"],
                datos.validated_data["ciclo"],
                [s.id for s in datos.validated_data.get("sedes_conservar", [])],
            )
        except LimitesExcedidos as exc:
            return Response(
                {
                    "detail": str(exc),
                    "codigo": exc.codigo,
                    "sedes": exc.sedes,
                    "usuarios": exc.usuarios,
                    "almacenamiento": exc.almacenamiento,
                },
                status=status.HTTP_409_CONFLICT,
            )
        except PasarelaError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response(vista)


class CambiarPlanView(APIView):
    """Cambia el plan sobre la misma suscripción, con prorrateo inmediato."""

    permission_classes = [EsAdmin]

    def post(self, request):
        datos = CambioPlanSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        suscripcion = _suscripcion_actual(request)
        if suscripcion is None:
            return Response(
                {"detail": "No hay una organización configurada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            suscripcion = cambiar_plan(
                suscripcion.organizacion,
                datos.validated_data["plan"],
                datos.validated_data["ciclo"],
                [s.id for s in datos.validated_data.get("sedes_conservar", [])],
            )
        except LimitesExcedidos as exc:
            return Response(
                {
                    "detail": str(exc),
                    "codigo": exc.codigo,
                    "sedes": exc.sedes,
                    "usuarios": exc.usuarios,
                    "almacenamiento": exc.almacenamiento,
                },
                status=status.HTTP_409_CONFLICT,
            )
        except PasarelaError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response(SuscripcionSerializer(suscripcion).data)


class CreditoView(APIView):
    """Saldo a favor del cliente en la pasarela (crédito por cambios de plan)."""

    permission_classes = [EsAdmin]

    def get(self, request):
        suscripcion = _suscripcion_actual(request)
        if suscripcion is None:
            return Response(
                {"detail": "No hay una organización configurada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            saldos = saldo_credito(suscripcion.organizacion)
        except PasarelaError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response({"saldos": saldos})


class PortalView(APIView):
    """URL del portal de Paddle para cambiar tarjeta o cancelar."""

    permission_classes = [EsAdmin]

    def post(self, request):
        suscripcion = _suscripcion_actual(request)
        if suscripcion is None:
            return Response(
                {"detail": "No hay una organización configurada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            from .pasarelas.fabrica import obtener_pasarela

            url = obtener_pasarela().crear_portal(suscripcion=suscripcion)
        except PasarelaError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response({"url": url})


class ActivarManualView(APIView):
    """Activación desde el admin (demo o mientras la pasarela aprueba la cuenta)."""

    permission_classes = [EsAdmin]

    def post(self, request):
        datos = ActivacionManualSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        suscripcion = _suscripcion_actual(request)
        if suscripcion is None:
            return Response(
                {"detail": "No hay una organización configurada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        if not es_admin(request.user):  # defensa extra además del permiso
            return Response(
                {"detail": "Solo el administrador puede activar la suscripción."},
                status=status.HTTP_403_FORBIDDEN,
            )
        suscripcion = activar_manual(
            suscripcion.organizacion,
            datos.validated_data["plan"],
            datos.validated_data["ciclo"],
            dias=datos.validated_data.get("dias"),
            nota=datos.validated_data.get("nota", ""),
        )
        return Response(SuscripcionSerializer(suscripcion).data)


class ConfigPagoView(APIView):
    """Datos públicos para abrir Paddle.js en la página /pagar."""

    permission_classes = [AllowAny]

    def get(self, request):
        base = settings.FRONTEND_URL.rstrip("/")
        # El token es público (client-side). El ID de cliente de Paddle solo se
        # entrega a una sesión autenticada: Paddle retiene cobros con él.
        cliente_id = None
        if request.user.is_authenticated:
            suscripcion = _suscripcion_actual(request)
            if suscripcion is not None:
                cliente_id = suscripcion.cliente_externo_id or None
        return Response(
            {
                "token": settings.PASARELA_CLIENT_TOKEN,
                "ambiente": (
                    "production"
                    if settings.PASARELA_MODO == "produccion"
                    else "sandbox"
                ),
                "cliente_id": cliente_id,
                "url_exito": f"{base}/suscripcion?pago=exito",
                "url_cancelar": f"{base}/suscripcion?pago=cancelado",
            }
        )


class FacturaListView(APIView):
    permission_classes = [EsAdmin]

    def get(self, request):
        suscripcion = _suscripcion_actual(request)
        if suscripcion is None:
            return Response(
                {"detail": "No hay una organización configurada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        facturas = FacturaSuscripcion.objects.filter(suscripcion=suscripcion)
        return Response(
            FacturaSuscripcionSerializer(facturas, many=True).data
        )


class WebhookView(APIView):
    """Webhook de la pasarela. Sin sesión ni CSRF: la firma es la autenticación."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, proveedor: str):
        try:
            evento, duplicado, ignorado = procesar_webhook(proveedor, request)
        except WebhookInvalido as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN
            )
        except PasarelaError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_404_NOT_FOUND
                if "desconocida" in str(exc)
                else status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        except ValueError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        return Response(
            {
                "recibido": True,
                "duplicado": duplicado,
                "ignorado": ignorado,
                "evento": evento.tipo or evento.evento_id,
            }
        )
