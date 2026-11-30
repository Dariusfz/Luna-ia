"""
Endpoints de los recordatorios de citas.

- `/api/agente/recordatorios/...`: los usa n8n con el token de servicio.
- `/api/agente/panel/recordatorios/...`: los usa el personal desde el ERP.

El envío real, la plantilla y la interpretación de la respuesta están en
`recordatorios.py`; aquí solo se expone y se filtra por permisos.
"""

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from users.permisos import EsAdmin, filtrar_por_sede

from . import recordatorios
from .autenticacion import EsAgente, TokenServicioAuthentication
from .models import RecordatorioCita
from .panel import PuedeGestionarAgente


def _serializar_cita(cita, recordatorio=None):
    return {
        "atencion_id": cita.pk,
        "recordatorio_id": recordatorio.pk if recordatorio else None,
        "paciente": f"{cita.paciente.nombres} {cita.paciente.apellidos}",
        "telefono": recordatorio.telefono
        if recordatorio
        else recordatorios.telefono_normalizado(cita.paciente.telefono),
        "fecha": cita.fecha.isoformat(),
        "hora": cita.hora_inicio.strftime("%H:%M"),
        "hora_fin": cita.hora_fin.strftime("%H:%M"),
        "sede": cita.sede.nombre,
        "doctor": f"{cita.doctor.nombres} {cita.doctor.apellidos}",
        "tratamiento": cita.tipo_trabajo.nombre,
        "estado_cita": cita.estado,
        "estado": recordatorio.estado if recordatorio else "pendiente",
        "enviado": recordatorio.enviado.isoformat() if recordatorio and recordatorio.enviado else None,
        "respondido": recordatorio.respondido.isoformat()
        if recordatorio and recordatorio.respondido
        else None,
        "respuesta": recordatorio.respuesta if recordatorio else "",
        "mensaje": recordatorios.texto_recordatorio(cita),
    }


def _mapa_recordatorios(fecha, citas):
    return {
        r.atencion_id: r
        for r in RecordatorioCita.objects.filter(
            atencion__in=citas, fecha_cita=fecha
        ).select_related("atencion")
    }


class RecordatoriosPendientesView(APIView):
    """GET /api/agente/recordatorios/pendientes/?fecha=AAAA-MM-DD (n8n)."""

    authentication_classes = [TokenServicioAuthentication]
    permission_classes = [EsAgente]

    def get(self, request):
        fecha = recordatorios.fecha_valida(request.query_params.get("fecha"))
        citas = list(recordatorios.citas_para(fecha))
        mapa = _mapa_recordatorios(fecha, citas)
        return Response(
            {
                "fecha": fecha.isoformat(),
                "total": len(citas),
                "citas": [_serializar_cita(c, mapa.get(c.pk)) for c in citas],
            }
        )


class EnviarRecordatoriosView(APIView):
    """POST /api/agente/recordatorios/enviar/ (n8n)."""

    authentication_classes = [TokenServicioAuthentication]
    permission_classes = [EsAgente]

    def post(self, request):
        fecha = recordatorios.fecha_valida(
            request.data.get("fecha") or request.query_params.get("fecha")
        )
        forzar = str(
            request.data.get("forzar") or request.query_params.get("forzar") or ""
        ).lower() in {"1", "true", "si", "sí", "yes"}
        resultado = recordatorios.enviar_recordatorios(fecha, forzar=forzar)
        # n8n solo necesita los contadores: no se le envían nombres de pacientes
        # para no dejarlos en el historial de ejecuciones.
        resultado.pop("citas", None)
        return Response(resultado)


class ResumenAdminView(APIView):
    """POST /api/agente/recordatorios/resumen-admin/ (n8n)."""

    authentication_classes = [TokenServicioAuthentication]
    permission_classes = [EsAgente]

    def post(self, request):
        fecha = recordatorios.fecha_valida(
            request.data.get("fecha") or request.query_params.get("fecha")
        )
        resultado = recordatorios.enviar_resumen_admin(fecha)
        # El texto contiene nombres de pacientes; n8n no lo necesita.
        resultado.pop("texto", None)
        return Response(resultado)


class PanelRecordatoriosView(APIView):
    """GET /api/agente/panel/recordatorios/?fecha=AAAA-MM-DD."""

    permission_classes = [IsAuthenticated, PuedeGestionarAgente]

    def get(self, request):
        fecha = recordatorios.fecha_valida(request.query_params.get("fecha"))
        consulta = filtrar_por_sede(recordatorios.citas_para(fecha), request.user)
        citas = list(consulta)
        mapa = _mapa_recordatorios(fecha, citas)
        filas = [_serializar_cita(c, mapa.get(c.pk)) for c in citas]
        return Response(
            {
                "fecha": fecha.isoformat(),
                "total": len(filas),
                "resumen": {
                    "enviados": sum(1 for f in filas if f["estado"] == "enviado"),
                    "confirmados": sum(1 for f in filas if f["estado"] == "confirmado"),
                    "no_asistiran": sum(
                        1 for f in filas if f["estado"] == "no_asistira"
                    ),
                    "reprogramar": sum(1 for f in filas if f["estado"] == "reprogramar"),
                    "pendientes": sum(
                        1
                        for f in filas
                        if f["estado"] in {"pendiente", "error", "enviando"}
                    ),
                    "sin_telefono": sum(1 for f in filas if not f["telefono"]),
                },
                "citas": filas,
            }
        )


class PanelEnviarRecordatoriosView(APIView):
    """POST /api/agente/panel/recordatorios/enviar/ (solo administrador)."""

    permission_classes = [IsAuthenticated, EsAdmin]

    def post(self, request):
        fecha = recordatorios.fecha_valida(
            request.data.get("fecha") or request.query_params.get("fecha")
        )
        return Response(recordatorios.enviar_recordatorios(fecha))


class PanelEnviarRecordatorioIndividualView(APIView):
    """POST /api/agente/panel/recordatorios/<atencion_id>/enviar/ (solo admin)."""

    permission_classes = [IsAuthenticated, EsAdmin]

    def post(self, request, pk):
        fecha = recordatorios.fecha_valida(
            request.data.get("fecha") or request.query_params.get("fecha")
        )
        forzar = str(
            request.data.get("forzar") or request.query_params.get("forzar") or ""
        ).lower() in {"1", "true", "si", "sí", "yes"}
        resultado = recordatorios.enviar_recordatorio_individual(
            pk, fecha, forzar=forzar
        )
        if resultado is None:
            return Response(
                {"detail": "No hay una cita con ese identificador para esa fecha."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(resultado)


class PanelResumenAdminView(APIView):
    """POST /api/agente/panel/recordatorios/resumen/ (solo administrador)."""

    permission_classes = [IsAuthenticated, EsAdmin]

    def post(self, request):
        fecha = recordatorios.fecha_valida(
            request.data.get("fecha") or request.query_params.get("fecha")
        )
        resultado = recordatorios.enviar_resumen_admin(fecha)
        if not resultado["enviados"]:
            return Response(
                {
                    **resultado,
                    "error": "No hay números ADMIN_WHATSAPP configurados o el envío falló.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(resultado)
