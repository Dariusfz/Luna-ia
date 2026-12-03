"""Crea el catálogo de LUNA-IA en Paddle (sandbox por defecto).

Un producto por plan, con precio mensual y anual, 7 días de prueba y precios
por país (GBP/EUR/AUD). Los importes van en la unidad mínima, como texto.

Uso:
    python manage.py crear_catalogo_paddle --dry-run
    python manage.py crear_catalogo_paddle
    python manage.py crear_catalogo_paddle --plan basico --dias-prueba 7

Requiere en el entorno:
    PASARELA_PROVEEDOR=paddle
    PASARELA_MODO=sandbox
    PASARELA_API_KEY=...
"""

import json

import httpx
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from suscripciones.models import Plan

# Importes en la unidad mínima: "5900" = USD 59.00 (ver suscripciones/migraciones/0010).
# El anual es 10 meses (2 meses gratis), igual que en el plan comercial.
# Los precios por país (GB/IE/AU) se escalaron con el mismo factor que USD:
#   revisar antes de publicar el catálogo en producción.
CATALOGO = {
    "basico": {
        "nombre": "Básico",
        "descripcion": "Plan Básico de LUNA-IA: agenda, pacientes, caja, WhatsApp y 1 sede.",
        "mensual": "5900",
        "anual": "59000",
        "overrides": {
            "GB": {"moneda": "GBP", "mensual": "4700", "anual": "47000"},
            "IE": {"moneda": "EUR", "mensual": "5400", "anual": "54000"},
            "AU": {"moneda": "AUD", "mensual": "9000", "anual": "90000"},
        },
    },
    "profesional": {
        "nombre": "Profesional",
        "descripcion": "Plan Profesional de LUNA-IA: todos los módulos, IA y hasta 2 sedes.",
        "mensual": "11900",
        "anual": "119000",
        "overrides": {
            "GB": {"moneda": "GBP", "mensual": "9500", "anual": "95000"},
            "IE": {"moneda": "EUR", "mensual": "10700", "anual": "107000"},
            "AU": {"moneda": "AUD", "mensual": "17900", "anual": "179000"},
        },
    },
    "clinica": {
        "nombre": "Clínica",
        "descripcion": "Plan Clínica de LUNA-IA: 3 sedes, reportes y soporte prioritario.",
        "mensual": "21900",
        "anual": "219000",
        "overrides": {
            "GB": {"moneda": "GBP", "mensual": "17500", "anual": "175000"},
            "IE": {"moneda": "EUR", "mensual": "19800", "anual": "198000"},
            "AU": {"moneda": "AUD", "mensual": "33000", "anual": "330000"},
        },
    },
}


class Command(BaseCommand):
    help = "Crea productos, precios y overrides por país en Paddle (sandbox)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--plan",
            action="append",
            choices=sorted(CATALOGO),
            help="Código de plan a crear. Se puede repetir. Por defecto, todos.",
        )
        parser.add_argument(
            "--dias-prueba",
            type=int,
            default=7,
            help="Días de prueba gratuita en cada precio (0 = sin prueba).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Muestra los payloads sin llamar a Paddle ni guardar IDs.",
        )
        parser.add_argument(
            "--permitir-produccion",
            action="store_true",
            help="Permite ejecutar con PASARELA_MODO=produccion (cobros reales).",
        )

    def handle(self, *args, **opciones):
        if opciones["dias_prueba"] < 0:
            raise CommandError("Los días de prueba no pueden ser negativos.")

        modo = settings.PASARELA_MODO
        if modo != "sandbox" and not opciones["permitir_produccion"]:
            raise CommandError(
                "PASARELA_MODO no es sandbox. Usa --permitir-produccion si de "
                "verdad vas a crear el catálogo en producción."
            )

        if not opciones["dry_run"] and not settings.PASARELA_API_KEY:
            raise CommandError(
                "Falta PASARELA_API_KEY en backend/.env (usa la clave sandbox, "
                "contiene `_sdbx`)."
            )

        codigos = opciones["plan"] or list(CATALOGO)
        planes = {plan.codigo: plan for plan in Plan.objects.filter(codigo__in=codigos)}
        faltantes = [codigo for codigo in codigos if codigo not in planes]
        if faltantes:
            raise CommandError(
                f"No existen estos planes en la BD: {', '.join(faltantes)}. "
                "Ejecuta primero las migraciones."
            )

        for codigo in codigos:
            self._crear_plan(
                planes[codigo],
                CATALOGO[codigo],
                opciones["dias_prueba"],
                opciones["dry_run"],
            )

        self._resumen(codigos, planes)

    # --- Paddle -------------------------------------------------------------

    def _base_url(self):
        if settings.PASARELA_API_URL:
            return settings.PASARELA_API_URL.rstrip("/")
        if settings.PASARELA_MODO == "produccion":
            return "https://api.paddle.com"
        return "https://sandbox-api.paddle.com"

    def _post(self, ruta, datos):
        try:
            respuesta = httpx.post(
                f"{self._base_url()}{ruta}",
                json=datos,
                headers={
                    "Authorization": f"Bearer {settings.PASARELA_API_KEY}",
                    "Content-Type": "application/json",
                },
                timeout=30,
            )
        except httpx.HTTPError as exc:
            raise CommandError(f"No se pudo contactar a Paddle: {exc}") from exc

        if respuesta.status_code >= 400:
            detalle = respuesta.text[:800]
            try:
                error = respuesta.json().get("error", {})
                detalle = error.get("detail") or error.get("code") or detalle
            except ValueError:
                pass
            raise CommandError(
                f"Paddle respondió {respuesta.status_code} en {ruta}: {detalle}"
            )
        return respuesta.json().get("data", {})

    def _payload_producto(self, plan, datos):
        descripcion = datos["descripcion"] or f"Plan {plan.nombre} de LUNA-IA"
        return {
            "name": plan.nombre,
            "description": descripcion[:500],
            "tax_category": "saas",
            "custom_data": {"plan_codigo": plan.codigo},
        }

    def _payload_precio(self, plan, datos, ciclo, dias_prueba):
        anual = ciclo == "anual"
        clave = "anual" if anual else "mensual"
        payload = {
            "description": f"{plan.nombre} · {'anual' if anual else 'mensual'} (USD)",
            "name": "Anual" if anual else "Mensual",
            "product_id": plan.producto_externo_id,
            "billing_cycle": {
                "interval": "year" if anual else "month",
                "frequency": 1,
            },
            "unit_price": {
                "amount": datos[clave],
                "currency_code": "USD",
            },
            "custom_data": {"plan_codigo": plan.codigo, "ciclo": ciclo},
            "unit_price_overrides": [
                {
                    "country_codes": [pais],
                    "unit_price": {
                        "amount": override[clave],
                        "currency_code": override["moneda"],
                    },
                }
                for pais, override in datos["overrides"].items()
            ],
        }
        if dias_prueba:
            payload["trial_period"] = {
                "interval": "day",
                "frequency": dias_prueba,
                "requires_payment_method": True,
            }
        return payload

    def _crear_plan(self, plan, datos, dias_prueba, dry_run):
        self.stdout.write(
            self.style.MIGRATE_HEADING(f"\n{plan.nombre} ({plan.codigo})")
        )

        producto = self._payload_producto(plan, datos)
        if dry_run:
            self.stdout.write("Producto:")
            self.stdout.write(json.dumps(producto, indent=2, ensure_ascii=False))

        if not plan.producto_externo_id:
            if dry_run:
                self.stdout.write(
                    "  (dry-run) el producto se crearía al ejecutar de verdad."
                )
                plan.producto_externo_id = "pro_DRY_RUN"
            else:
                creado = self._post("/products", producto)
                plan.producto_externo_id = creado["id"]
                plan.save(update_fields=["producto_externo_id"])
                self.stdout.write(
                    self.style.SUCCESS(f"  Producto {plan.producto_externo_id}")
                )
        else:
            self.stdout.write(f"  Producto ya configurado: {plan.producto_externo_id}")

        for ciclo, campo in (
            ("mensual", "price_externo_mensual"),
            ("anual", "price_externo_anual"),
        ):
            if getattr(plan, campo):
                self.stdout.write(
                    f"  Precio {ciclo} ya configurado: {getattr(plan, campo)}"
                )
                continue

            payload = self._payload_precio(plan, datos, ciclo, dias_prueba)
            if dry_run:
                self.stdout.write(f"Precio {ciclo}:")
                self.stdout.write(
                    json.dumps(payload, indent=2, ensure_ascii=False)
                )
                setattr(plan, campo, f"pri_DRY_RUN_{ciclo}")
                continue

            creado = self._post("/prices", payload)
            setattr(plan, campo, creado["id"])
            plan.save(update_fields=[campo])
            self.stdout.write(
                self.style.SUCCESS(
                    f"  Precio {ciclo}: {getattr(plan, campo)} "
                    f"(USD {int(datos[ciclo]) / 100:.2f})"
                )
            )

    def _resumen(self, codigos, planes):
        self.stdout.write(self.style.MIGRATE_HEADING("\nMapeo para Plan en el ERP"))
        self.stdout.write(
            f"{'Plan':<14} {'Producto':<30} {'Mensual':<30} Anual"
        )
        for codigo in codigos:
            plan = planes[codigo]
            self.stdout.write(
                f"{codigo:<14} {plan.producto_externo_id or '—':<30} "
                f"{plan.price_externo_mensual or '—':<30} "
                f"{plan.price_externo_anual or '—'}"
            )

        self.stdout.write(
            self.style.MIGRATE_HEADING("\nPrecios por país (unidad mínima)")
        )
        for codigo in codigos:
            datos = CATALOGO[codigo]
            for pais, override in datos["overrides"].items():
                self.stdout.write(
                    f"  {codigo:<14} {pais}: "
                    f"{override['moneda']} {int(override['mensual']) / 100:.2f}/mes · "
                    f"{override['moneda']} {int(override['anual']) / 100:.2f}/año"
                )
        self.stdout.write("")
