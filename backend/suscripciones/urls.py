from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    AccesoView,
    ActivarManualView,
    CambiarPlanView,
    CheckoutView,
    ConfigPagoView,
    CreditoView,
    FacturaListView,
    PlanViewSet,
    PortalView,
    PrevisualizarCambioView,
    SuscripcionActualView,
    WebhookView,
)

router = DefaultRouter()
router.register("planes", PlanViewSet, basename="plan")

urlpatterns = [
    path("actual/", SuscripcionActualView.as_view(), name="suscripcion-actual"),
    path("acceso/", AccesoView.as_view(), name="suscripcion-acceso"),
    path("config/", ConfigPagoView.as_view(), name="suscripcion-config"),
    path("checkout/", CheckoutView.as_view(), name="suscripcion-checkout"),
    path(
        "cambio/preview/",
        PrevisualizarCambioView.as_view(),
        name="suscripcion-cambio-preview",
    ),
    path("cambio/", CambiarPlanView.as_view(), name="suscripcion-cambio"),
    path("credito/", CreditoView.as_view(), name="suscripcion-credito"),
    path("portal/", PortalView.as_view(), name="suscripcion-portal"),
    path("activar/", ActivarManualView.as_view(), name="suscripcion-activar"),
    path("facturas/", FacturaListView.as_view(), name="suscripcion-facturas"),
    path("webhooks/<str:proveedor>/", WebhookView.as_view(), name="suscripcion-webhook"),
    path("", include(router.urls)),
]
