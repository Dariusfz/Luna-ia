from django.urls import path

from .panel import (
    ConsumoIAView,
    ConversacionPanelActualizarView,
    ConversacionPanelDetalleView,
    ConversacionesPanelView,
    EstadoAgenteView,
    ResumenAgenteView,
)
from .recordatorios_views import (
    EnviarRecordatoriosView,
    PanelEnviarRecordatorioIndividualView,
    PanelEnviarRecordatoriosView,
    PanelRecordatoriosView,
    PanelResumenAdminView,
    RecordatoriosPendientesView,
    ResumenAdminView,
)
from .views import SedesAgenteView
from .webhook import WebhookEvolutionView

urlpatterns = [
    path("sedes/", SedesAgenteView.as_view(), name="agente-sedes"),
    path(
        "recordatorios/pendientes/",
        RecordatoriosPendientesView.as_view(),
        name="agente-recordatorios-pendientes",
    ),
    path(
        "recordatorios/enviar/",
        EnviarRecordatoriosView.as_view(),
        name="agente-recordatorios-enviar",
    ),
    path(
        "recordatorios/resumen-admin/",
        ResumenAdminView.as_view(),
        name="agente-recordatorios-resumen-admin",
    ),
    path(
        "panel/recordatorios/",
        PanelRecordatoriosView.as_view(),
        name="agente-panel-recordatorios",
    ),
    path(
        "panel/recordatorios/enviar/",
        PanelEnviarRecordatoriosView.as_view(),
        name="agente-panel-recordatorios-enviar",
    ),
    path(
        "panel/recordatorios/<int:pk>/enviar/",
        PanelEnviarRecordatorioIndividualView.as_view(),
        name="agente-panel-recordatorio-individual",
    ),
    path(
        "panel/recordatorios/resumen/",
        PanelResumenAdminView.as_view(),
        name="agente-panel-recordatorios-resumen",
    ),
    path(
        "webhook/evolution/<str:secreto>/",
        WebhookEvolutionView.as_view(),
        name="agente-webhook-evolution",
    ),
    path(
        "panel/estado/",
        EstadoAgenteView.as_view(),
        name="agente-panel-estado",
    ),
    path(
        "panel/resumen/",
        ResumenAgenteView.as_view(),
        name="agente-panel-resumen",
    ),
    path(
        "panel/consumo-ia/",
        ConsumoIAView.as_view(),
        name="agente-panel-consumo-ia",
    ),
    path(
        "panel/conversaciones/",
        ConversacionesPanelView.as_view(),
        name="agente-panel-conversaciones",
    ),
    path(
        "panel/conversaciones/<int:pk>/",
        ConversacionPanelDetalleView.as_view(),
        name="agente-panel-conversacion",
    ),
    path(
        "panel/conversaciones/<int:pk>/actualizar/",
        ConversacionPanelActualizarView.as_view(),
        name="agente-panel-conversacion-actualizar",
    ),
]
