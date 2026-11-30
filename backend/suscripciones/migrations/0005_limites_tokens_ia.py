from django.db import migrations

# Nuevos límites de IA por plan (30/11/2026). El costo real del proveedor es
# mucho menor que el precio del plan; el límite queda como protección de uso.
LIMITES = {
    "basico": (2_000_000, "2 millones de tokens de IA al mes"),
    "profesional": (10_000_000, "10 millones de tokens de IA al mes"),
    "clinica": (25_000_000, "25 millones de tokens de IA al mes"),
}


def subir_limites(apps, schema_editor):
    Plan = apps.get_model("suscripciones", "Plan")
    Suscripcion = apps.get_model("suscripciones", "Suscripcion")

    for codigo, (limite, texto) in LIMITES.items():
        plan = Plan.objects.filter(codigo=codigo).first()
        if plan is None:
            continue
        caracteristicas = [
            item
            for item in (plan.caracteristicas or [])
            if "tokens de IA" not in item
        ]
        caracteristicas.append(texto)
        plan.limite_tokens_llm = limite
        plan.caracteristicas = caracteristicas
        plan.save(update_fields=["limite_tokens_llm", "caracteristicas"])

    # Reflejar el nuevo límite en las organizaciones que ya tienen plan.
    for suscripcion in Suscripcion.objects.select_related("plan").all():
        if suscripcion.plan_id and suscripcion.organizacion_id:
            organizacion = suscripcion.organizacion
            organizacion.limite_tokens_llm_mensual = (
                suscripcion.plan.limite_tokens_llm
            )
            organizacion.save(update_fields=["limite_tokens_llm_mensual"])


class Migration(migrations.Migration):
    dependencies = [("suscripciones", "0004_historicalsuscripcion_checkout_pendiente_en_and_more")]

    operations = [migrations.RunPython(subir_limites, migrations.RunPython.noop)]
