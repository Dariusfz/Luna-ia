"""
Migra las sedes que en realidad son clínicas externas al catálogo LugarExterno.

- Crea/actualiza un LugarExterno por cada sede que no sea la sede interna.
- Desactiva esas sedes para que no aparezcan en la agenda interna.
- Pasa usuarios y doctores propios a la sede interna.
- No borra atenciones, pacientes ni historial: solo desactiva la sede.

Uso:
    python manage.py migrar_sedes_a_externas --dry-run
    python manage.py migrar_sedes_a_externas
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from sedes.models import LugarExterno, Sede
from users.models import Doctor, Usuario


class Command(BaseCommand):
    help = "Convierte sedes externas en lugares externos y deja una sola sede interna."

    def add_arguments(self, parser):
        parser.add_argument(
            "--mantener",
            default="ODEM",
            help="Nombre de la sede que se mantiene como interna (por defecto ODEM).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Muestra lo que haría sin cambiar la base de datos.",
        )

    def handle(self, *args, **options):
        mantener_nombre = options["mantener"].strip()
        interna = Sede.objects.filter(nombre__iexact=mantener_nombre).first()
        if interna is None:
            raise CommandError(f"No existe la sede interna «{mantener_nombre}».")

        externas = list(Sede.objects.exclude(pk=interna.pk).order_by("nombre"))
        if not externas:
            self.stdout.write("No hay sedes externas para migrar.")
            return

        self.stdout.write(
            f"Sede interna: {interna.nombre} (#{interna.pk}). "
            f"Sedes a convertir: {len(externas)}."
        )
        if options["dry_run"]:
            for sede in externas:
                self.stdout.write(f"  - {sede.nombre} -> LugarExterno, sede inactiva")
            return

        with transaction.atomic():
            for sede in externas:
                lugar, creado = LugarExterno.objects.get_or_create(
                    nombre=sede.nombre,
                    defaults={
                        "direccion": sede.direccion,
                        "contacto": sede.telefono,
                        "activo": True,
                        "observaciones": f"Migrado desde la sede #{sede.pk}.",
                    },
                )
                if not creado:
                    nota = f"Migrado desde la sede #{sede.pk}."
                    cambios = []
                    if sede.direccion and lugar.direccion != sede.direccion:
                        lugar.direccion = sede.direccion
                        cambios.append("direccion")
                    if sede.telefono and lugar.contacto != sede.telefono:
                        lugar.contacto = sede.telefono
                        cambios.append("contacto")
                    if not lugar.activo:
                        lugar.activo = True
                        cambios.append("activo")
                    if lugar.observaciones != nota:
                        lugar.observaciones = nota
                        cambios.append("observaciones")
                    if cambios:
                        lugar.save(update_fields=cambios)

                sede.activa = False
                sede.save(update_fields=["activa"])
                self.stdout.write(
                    f"  - {sede.nombre}: lugar externo "
                    f"{'creado' if creado else 'actualizado'} y sede desactivada."
                )

            # Usuarios con sedes externas pasan a la sede interna.
            usuarios = Usuario.objects.filter(sedes__in=externas).distinct()
            for usuario in usuarios:
                usuario.sedes.add(interna)
                usuario.sedes.remove(*externas)
                self.stdout.write(
                    f"  - Usuario {usuario.username}: asignado a {interna.nombre}."
                )

            # Las sedes externas dejan de estar asignadas a los doctores. Los
            # doctores propios pasan a la sede interna; los contratados pueden
            # seguir eligiéndose en atenciones externas sin sede fija.
            doctores = Doctor.objects.filter(sedes__in=externas).distinct()
            for doctor in doctores:
                doctor.sedes.remove(*externas)
                if doctor.tipo == Doctor.Tipo.PROPIO:
                    doctor.sedes.add(interna)
                    self.stdout.write(
                        f"  - Doctor {doctor.nombres} {doctor.apellidos}: "
                        f"asignado a {interna.nombre}."
                    )
                else:
                    self.stdout.write(
                        f"  - Doctor {doctor.nombres} {doctor.apellidos}: "
                        "retirado de las sedes externas."
                    )

        self.stdout.write(
            self.style.SUCCESS(
                "Migración completada. Las atenciones históricas se conservan "
                "en las sedes desactivadas."
            )
        )
