from django.contrib import admin

from .models import TipoTrabajo


@admin.register(TipoTrabajo)
class TipoTrabajoAdmin(admin.ModelAdmin):
    list_display = ("nombre", "ambito", "activo")
    list_filter = ("activo", "ambito", "especialidades")
    search_fields = ("nombre", "especialidades__nombre")
    filter_horizontal = ("especialidades",)
