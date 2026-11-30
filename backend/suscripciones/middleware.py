"""Middleware que aplica módulos del plan y bloqueo por suscripción vencida.

Se usa middleware (y no solo permisos DRF) porque muchos viewsets declaran sus
propios `permission_classes` y no heredan los defaults. Aquí se revisa toda la
API antes de llegar a la vista.
"""

from django.http import JsonResponse

from .modulos import etiqueta, modulo_para_ruta
from .services import organizacion_de, obtener_suscripcion

METODOS_LECTURA = ("GET", "HEAD", "OPTIONS")


class SuscripcionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        bloqueo = self._bloqueo(request)
        if bloqueo is not None:
            return bloqueo
        return self.get_response(request)

    def _bloqueo(self, request):
        if not request.path.startswith("/api/"):
            return None
        usuario = getattr(request, "user", None)
        if not usuario or not usuario.is_authenticated or usuario.is_superuser:
            return None

        modulo = modulo_para_ruta(request.path)
        if not modulo:
            return None

        organizacion = organizacion_de(usuario)
        if organizacion is None:
            return None
        suscripcion = obtener_suscripcion(organizacion)

        if not suscripcion.puede_usar(modulo):
            return JsonResponse(
                {
                    "detail": (
                        f"Tu plan no incluye el módulo «{etiqueta(modulo)}». "
                        "Cambia de plan para usarlo."
                    ),
                    "codigo": "modulo_no_incluido",
                },
                status=403,
            )

        if (
            request.method not in METODOS_LECTURA
            and not suscripcion.acceso_permitido
        ):
            return JsonResponse(
                {
                    "detail": (
                        "La suscripción está vencida. El sistema está en solo "
                        "lectura hasta que se registre el pago."
                    ),
                    "codigo": "suscripcion_vencida",
                },
                status=403,
            )
        return None
