from django.conf import settings

from .base import PasarelaBase, PasarelaError
from .manual import ManualPasarela
from .paddle import PaddlePasarela

_PASARELAS = {
    "manual": ManualPasarela,
    "paddle": PaddlePasarela,
}


def obtener_pasarela(nombre: str | None = None) -> PasarelaBase:
    clave = (nombre or settings.PASARELA_PROVEEDOR or "manual").lower()
    clase = _PASARELAS.get(clave)
    if clase is None:
        raise PasarelaError(f"Pasarela desconocida: {clave}")
    return clase()
