from django.contrib import admin

# Register your models here.

from .models import Printer, PrinterLog, PrinterDailyStat, SupplyLevel


class SupplyLevelInline(admin.TabularInline):
    """Shows toner levels directly inside the Log view"""
    model = SupplyLevel
    extra = 0
    readonly_fields = ('name', 'category', 'level_percent', 'max_capacity', 'current_level')
    can_delete = False

@admin.register(Printer)
class PrinterAdmin(admin.ModelAdmin):
    list_display = ('name', 'ip_address', 'model_name', 'location', 'active')
    search_fields = ('name', 'ip_address', 'model_name')
    list_filter = ('active', 'location')
    fieldsets = (
        (None, {
            'fields': ('name', 'ip_address', 'mac_address', 'model_name', 'location', 'active')
        }),
        ('Asset & Lifecycle', {
            'fields': ('purchase_date', 'warranty_expiry')
        }),
        ('Cost & Capacity', {
            'fields': ('cost_per_page_mono', 'cost_per_page_color', 'target_monthly_volume',
                       'maintenance_kit_capacity', 'energy_consumption_rate_watts')
        }),
    )

@admin.register(PrinterLog)
class PrinterLogAdmin(admin.ModelAdmin):
    list_display = ('printer', 'timestamp', 'event_type', 'status', 'error_code', 'total_pages')
    list_filter = ('event_type', 'status', 'timestamp', 'printer')
    inlines = [SupplyLevelInline]  # This shows the supplies inside the log
    readonly_fields = ('timestamp',)

@admin.register(PrinterDailyStat)
class PrinterDailyStatAdmin(admin.ModelAdmin):
    list_display = ('printer', 'date', 'total_pages_printed', 'jam_count', 'error_count',
                    'uptime_minutes', 'downtime_minutes', 'energy_usage_kwh')
    list_filter = ('date', 'printer')
    date_hierarchy = 'date'