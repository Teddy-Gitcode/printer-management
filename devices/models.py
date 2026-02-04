from django.db import models


class Printer(models.Model):
    """Enterprise printer asset with full configuration and cost tracking."""

    # Core identification
    name = models.CharField(max_length=100, blank=True, help_text="e.g., Finance Printer")
    ip_address = models.GenericIPAddressField(unique=True)
    mac_address = models.CharField(
        max_length=17, blank=True, null=True, help_text="Physical address for conflict detection"
    )
    serial_number = models.CharField(
        max_length=100, unique=True, null=True, blank=True, help_text="Device serial number"
    )
    model_name = models.CharField(max_length=100, blank=True, help_text="Auto-detected model")
    firmware_version = models.CharField(max_length=100, null=True, blank=True)
    sys_name = models.CharField(
        max_length=255, null=True, blank=True, help_text="Hostname (SNMP sysName)"
    )
    location = models.CharField(max_length=255, blank=True, help_text="SNMP sysLocation")
    active = models.BooleanField(default=True, help_text="Uncheck to stop polling this device")

    # Asset & lifecycle
    purchase_date = models.DateField(null=True, blank=True)
    warranty_expiry = models.DateField(null=True, blank=True)

    # Cost management (per page, in local currency)
    cost_per_page_mono = models.DecimalField(
        max_digits=10, decimal_places=4, null=True, blank=True, default=None
    )
    cost_per_page_color = models.DecimalField(
        max_digits=10, decimal_places=4, null=True, blank=True, default=None
    )

    # Energy & capacity
    energy_consumption_rate_watts = models.IntegerField(
        null=True, blank=True, help_text="Typical power draw in watts"
    )
    target_monthly_volume = models.IntegerField(
        null=True, blank=True, help_text="Expected monthly page count target"
    )
    maintenance_kit_capacity = models.IntegerField(
        null=True, blank=True, help_text="Pages between maintenance kit replacement"
    )

    def __str__(self):
        return f"{self.name} ({self.ip_address})"

    class Meta:
        verbose_name = "Printer"
        verbose_name_plural = "Printers"


class PrinterLog(models.Model):
    """Stores historical data for trending and root cause analysis."""

    class EventType(models.TextChoices):
        STATUS_CHECK = "STATUS_CHECK", "Status Check"
        PAPER_JAM = "PAPER_JAM", "Paper Jam"
        LOW_TONER = "LOW_TONER", "Low Toner"
        OFFLINE = "OFFLINE", "Offline"
        MAINTENANCE = "MAINTENANCE", "Maintenance"

    printer = models.ForeignKey(Printer, on_delete=models.CASCADE, related_name="logs")
    timestamp = models.DateTimeField(auto_now_add=True)
    total_pages = models.IntegerField(null=True)

    # Human-readable status from printer's SNMP alert table
    status = models.CharField(max_length=100, default="Unknown")

    # Deep-dive: exact text shown on printer screen (e.g., "Sleep mode on")
    console_display = models.CharField(max_length=255, null=True, blank=True)
    # Paper sources: list of dicts {source, size, capacity, current, status} (or legacy dict)
    tray_status = models.JSONField(default=list, blank=True)
    # List of active error/alert messages
    active_alerts = models.JSONField(default=list, blank=True)

    # Printer-reported system uptime in seconds (sysUpTime from SNMP)
    system_uptime_seconds = models.IntegerField(null=True, blank=True)

    # Event classification for root cause analysis
    event_type = models.CharField(
        max_length=20,
        choices=EventType.choices,
        default=EventType.STATUS_CHECK,
    )
    error_code = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        help_text="Vendor-specific error code, e.g., 40.00.01",
    )

    def __str__(self):
        return f"{self.printer.name} - {self.timestamp.strftime('%Y-%m-%d %H:%M')}"

    class Meta:
        verbose_name = "Printer Log"
        verbose_name_plural = "Printer Logs"
        ordering = ["-timestamp"]


class PrinterDailyStat(models.Model):
    """Aggregated daily performance for fast dashboard queries."""

    printer = models.ForeignKey(
        Printer, on_delete=models.CASCADE, related_name="daily_stats"
    )
    date = models.DateField(db_index=True)

    # Volume
    total_pages_printed = models.IntegerField(default=0)

    # Incidents
    jam_count = models.IntegerField(default=0)
    error_count = models.IntegerField(default=0)

    # Time breakdown (minutes)
    uptime_minutes = models.IntegerField(default=0)
    idle_minutes = models.IntegerField(default=0)
    downtime_minutes = models.IntegerField(default=0)

    # Energy (kWh) - typically: (uptime_minutes/60) * (watts/1000)
    energy_usage_kwh = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True
    )

    class Meta:
        verbose_name = "Printer Daily Stat"
        verbose_name_plural = "Printer Daily Stats"
        unique_together = [["printer", "date"]]
        ordering = ["-date"]

    def __str__(self):
        return f"{self.printer.name} - {self.date}"


class SupplyLevel(models.Model):
    """Tracks individual supplies (Black Toner, Waste Bin, etc.)"""

    log = models.ForeignKey(PrinterLog, on_delete=models.CASCADE, related_name="supplies")
    name = models.CharField(max_length=100)  # e.g., "Black Toner"
    category = models.CharField(max_length=50)  # e.g., "Toner", "Maintenance", "Waste"
    level_percent = models.IntegerField()
    max_capacity = models.IntegerField(null=True)
    current_level = models.IntegerField(null=True)

    def __str__(self):
        return f"{self.name}: {self.level_percent}%"

    class Meta:
        verbose_name = "Supply Level"
        verbose_name_plural = "Supply Levels"
