"""Catálogo de módulos que un plan puede habilitar.

El código de cada módulo se guarda en `Plan.modulos` (lista JSON). Los módulos
"core" (auth, sedes, personal, suscripción) no se listan aquí porque siempre
están disponibles para que la clínica pueda administrarse.
"""

MODULOS = {
    "pacientes": {
        "nombre": "Pacientes",
        "descripcion": "Fichas, búsqueda y datos de contacto.",
    },
    "agenda": {
        "nombre": "Agenda y citas",
        "descripcion": "Atenciones, lista de espera, doctores, especialidades y horarios.",
    },
    "historia": {
        "nombre": "Historia clínica",
        "descripcion": "Historia clínica y odontograma.",
    },
    "documentos": {
        "nombre": "Documentos",
        "descripcion": "Radiografías, fotos y consentimientos.",
    },
    "caja": {
        "nombre": "Caja y pagos",
        "descripcion": "Abonos de pacientes y pagos a doctores.",
    },
    "analitica": {
        "nombre": "Métricas y reportes",
        "descripcion": "Indicadores, gráficas e ingresos.",
    },
    "asistente": {
        "nombre": "Asistente IA",
        "descripcion": "Consultas internas en lenguaje natural.",
    },
    "whatsapp": {
        "nombre": "Agente de WhatsApp",
        "descripcion": "Citas por WhatsApp y recordatorios automáticos.",
    },
    "externas": {
        "nombre": "Atenciones externas",
        "descripcion": "Jornadas y trabajos fuera de las sedes.",
    },
    "inventario": {
        "nombre": "Inventario",
        "descripcion": "Insumos, stock por sede y órdenes de compra.",
    },
}

MODULOS_TODOS = list(MODULOS)

# El orden importa: las rutas más específicas van primero.
RUTAS_MODULO = (
    ("/api/analitica/asistente/", "asistente"),
    ("/api/analitica/", "analitica"),
    ("/api/agente/", "whatsapp"),
    ("/api/pacientes/", "pacientes"),
    ("/api/historias-clinicas/", "historia"),
    ("/api/odontogramas/", "historia"),
    ("/api/documentos/", "documentos"),
    ("/api/atenciones/", "agenda"),
    ("/api/lista-espera/", "agenda"),
    ("/api/doctores/", "agenda"),
    ("/api/tipos-trabajo/", "agenda"),
    ("/api/especialidades/", "agenda"),
    ("/api/horarios-sede/", "agenda"),
    ("/api/feriados/", "agenda"),
    ("/api/jornadas-externas/", "externas"),
    ("/api/pagos-doctores/", "caja"),
    ("/api/pagos/", "caja"),
    ("/api/caja/", "caja"),
    ("/api/inventario/", "inventario"),
)


def modulo_para_ruta(ruta: str) -> str | None:
    for prefijo, modulo in RUTAS_MODULO:
        if ruta.startswith(prefijo):
            return modulo
    return None


def etiqueta(modulo: str) -> str:
    return MODULOS.get(modulo, {}).get("nombre", modulo)


def detalle_modulos(codigos) -> list[dict]:
    return [
        {"codigo": codigo, **MODULOS[codigo]}
        for codigo in MODULOS_TODOS
        if codigo in codigos
    ]
