import csv
import json
from datetime import date, timedelta

from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import render, get_object_or_404

from .analytics import (
    calculate_cost_per_period,
    calculate_weekly_uptime,
    predict_maintenance_date,
    predict_toner_depletion,
)
from .models import Printer, PrinterDailyStat


def _format_uptime(seconds):
    """Format printer-reported uptime for display."""
    if seconds is None or seconds < 0:
        return None
    if seconds >= 86400:
        return f"{seconds // 86400}d"
    if seconds >= 3600:
        return f"{seconds // 3600}h"
    if seconds >= 60:
        return f"{seconds // 60}m"
    return f"{seconds}s"


def _get_status_tier(item):
    """Map color (from printer data) to NOC icon tier."""
    color = item.get("color", "")
    if color == "danger":
        return "critical"
    if color == "warning":
        return "warning"
    return "operational"


def _get_printer_data():
    """Build printer_data list for dashboard and partial views."""
    printers = Printer.objects.filter(active=True)
    printer_data = []

    for p in printers:
        # 2. Get the most recent log for this printer
        last_log = p.logs.order_by('-timestamp').first()
        
        # 3. If no log exists (new printer), set defaults
        if not last_log:
            printer_data.append({
                'printer': p,
                'status': 'Unknown',
                'pages': 'N/A',
                'supplies': [],
                'last_checked': 'Never',
                'color': 'secondary',
                'insight': '> No scan data. Run scan_printers command.',
                'primary_toner': None,
                'system_uptime_seconds': None,
                'system_uptime_display': None,
                'daily_jams': 0,
                'est_cost_today': None,
                'daily_idle_minutes': 0,
                'toner_depletion_days': None,
                'toner_depletion_date': None,
                'maintenance_date': None,
                'status_tier': 'critical',
            })
            continue

        # 4. Get supplies linked to that specific log
        supplies = last_log.supplies.all()
        
        # 5. Determine Alert Level - from printer data only, no predefined keywords
        # Printer responded + no alerts = OK. Has alerts = attention. Jam in alerts = critical. Toner from printer.
        status = last_log.status
        has_alerts = bool(status and status != "Online")
        jam_in_status = "jam" in status.lower()
        ip_conflict = "IP Conflict" in status or "MAC Changed" in status

        if ip_conflict:
            status_color = "warning"
        elif jam_in_status:
            status_color = "danger"
        elif has_alerts:
            status_color = "warning"
        else:
            status_color = "success"

        # Toner levels from printer (SNMP supplies) override
        for s in supplies:
            if s.level_percent < 5:
                status_color = "danger"  # Critical Toner
            elif s.level_percent < 20 and status_color != "danger":
                status_color = "warning"  # Low Toner warning

        # Primary toner for card's large progress bar (first toner or lowest)
        toners = [s for s in supplies if s.category == "Toner"]
        primary_toner = min(toners, key=lambda x: x.level_percent) if toners else None

        # Insight = printer-reported status
        insight = f"> {status}"

        # Today's daily stat for jams, cost, idle
        today_stat = PrinterDailyStat.objects.filter(printer=p, date=date.today()).first()
        daily_jams = today_stat.jam_count if today_stat else 0
        daily_idle = today_stat.idle_minutes if today_stat else 0
        est_cost_today = calculate_cost_per_period(p, date.today(), date.today())
        system_uptime_seconds = last_log.system_uptime_seconds  # From printer SNMP
        system_uptime_display = _format_uptime(system_uptime_seconds) if last_log.system_uptime_seconds else None
        toner_depletion = predict_toner_depletion(p)
        maintenance_date = predict_maintenance_date(p)

        toner_depletion_days = None
        if toner_depletion:
            toner_depletion_days = (toner_depletion - date.today()).days

        printer_data.append({
            'printer': p,
            'status': status,
            'pages': last_log.total_pages,
            'supplies': supplies,
            'last_checked': last_log.timestamp,
            'color': status_color,
            'insight': insight,
            'primary_toner': primary_toner,
            'system_uptime_seconds': system_uptime_seconds,
            'system_uptime_display': system_uptime_display,
            'daily_jams': daily_jams,
            'est_cost_today': est_cost_today,
            'daily_idle_minutes': daily_idle,
            'toner_depletion_days': toner_depletion_days,
            'toner_depletion_date': toner_depletion,
            'maintenance_date': maintenance_date,
        })

    for item in printer_data:
        item["status_tier"] = _get_status_tier(item)

    # Use color (not raw status) for accurate, mutually exclusive counts
    operational_count = sum(1 for x in printer_data if x.get("color") == "success")
    warning_count = sum(1 for x in printer_data if x.get("color") == "warning")
    critical_count = sum(1 for x in printer_data if x.get("color") == "danger")
    online_pct = (
        int(operational_count / len(printer_data) * 100) if printer_data else 0
    )
    return {
        "printer_data": printer_data,
        "total_devices": len(printer_data),
        "operational_count": operational_count,
        "warning_count": warning_count,
        "critical_count": critical_count,
        "online_count": operational_count,  # "Online" = operational (green)
        "online_pct": online_pct,
    }


def _get_fleet_chart_data():
    """Build 7-day trend and utilization for fleet-level charts."""
    week_ago = date.today() - timedelta(days=7)
    stats = list(
        PrinterDailyStat.objects.filter(date__gte=week_ago, date__lt=date.today())
        .values("date")
        .annotate(
            pages=Sum("total_pages_printed"),
            jams=Sum("jam_count"),
            working=Sum("uptime_minutes"),
            idle=Sum("idle_minutes"),
            down=Sum("downtime_minutes"),
        )
        .order_by("date")
    )
    labels = []
    pages_data = []
    jams_data = []
    for s in stats:
        d = s["date"]
        labels.append(d.strftime("%a %m/%d"))
        pages_data.append(s["pages"] or 0)
        jams_data.append(s["jams"] or 0)

    total_working = sum(s.get("working") or 0 for s in stats)
    total_idle = sum(s.get("idle") or 0 for s in stats)
    total_down = sum(s.get("down") or 0 for s in stats)
    total = total_working + total_idle + total_down
    if total == 0:
        total = 1
    util = {
        "working_pct": round(100 * total_working / total, 1),
        "idle_pct": round(100 * total_idle / total, 1),
        "downtime_pct": round(100 * total_down / total, 1),
    }

    return {
        "trend_labels": labels,
        "trend_pages": pages_data,
        "trend_jams": jams_data,
        "utilization": util,
    }


def dashboard(request):
    context = _get_printer_data()
    chart_data = _get_fleet_chart_data()
    context.update(chart_data)
    context["trend_labels"] = json.dumps(chart_data["trend_labels"])
    context["trend_pages"] = json.dumps(chart_data["trend_pages"])
    context["trend_jams"] = json.dumps(chart_data["trend_jams"])
    context["utilization"] = json.dumps(chart_data["utilization"])
    return render(request, "devices/dashboard.html", context)


def printer_list_partial(request):
    """Return only the printer grid HTML for HTMX polling."""
    context = _get_printer_data()
    return render(request, 'devices/partials/printer_list.html', context)


def printer_detail(request, printer_id):
    """Detail view for a single printer with deep-dive data and 30-day history."""
    printer = get_object_or_404(Printer, pk=printer_id)
    last_log = printer.logs.order_by("-timestamp").first()
    supplies = list(last_log.supplies.all()) if last_log else []
    toners = [s for s in supplies if s.category == "Toner"]

    # Deep-dive fields from latest log
    console_display = last_log.console_display if last_log else None
    raw_tray = (last_log.tray_status or []) if last_log else []
    # Normalize: new format is list of dicts (source, size, capacity, current, status); legacy is dict
    if isinstance(raw_tray, dict):
        tray_status_display = [{"source": k, "size": "", "capacity": None, "current": None, "status": v} for k, v in raw_tray.items()]
    else:
        tray_status_display = raw_tray if isinstance(raw_tray, list) else []
    active_alerts = (last_log.active_alerts or []) if last_log else []

    # Status color from printer data only
    status_color = "secondary"
    system_uptime_display = None
    if last_log:
        status = last_log.status
        has_alerts = bool(status and status != "Online")
        jam_in_status = "jam" in status.lower()
        ip_conflict = "IP Conflict" in status or "MAC Changed" in status
        if last_log.status == "Offline":
            status_color = "danger"
        elif ip_conflict:
            status_color = "warning"
        elif jam_in_status:
            status_color = "danger"
        elif has_alerts:
            status_color = "warning"
        else:
            status_color = "success"
        for s in supplies:
            if s.level_percent < 5:
                status_color = "danger"
            elif s.level_percent < 20 and status_color != "danger":
                status_color = "warning"
        system_uptime_display = _format_uptime(last_log.system_uptime_seconds)

    # Last 30 days of PrinterDailyStat for chart (Pages Printed)
    start_date = date.today() - timedelta(days=30)
    daily_stats = list(
        PrinterDailyStat.objects.filter(printer=printer, date__gte=start_date)
        .order_by("date")
        .values("date", "total_pages_printed")
    )
    history_labels = [s["date"].strftime("%Y-%m-%d") for s in daily_stats]
    history_pages = [s["total_pages_printed"] or 0 for s in daily_stats]

    context = {
        "printer": printer,
        "last_log": last_log,
        "supplies": supplies,
        "toners": toners,
        "console_display": console_display,
        "tray_status_display": tray_status_display,
        "active_alerts": active_alerts,
        "status_color": status_color,
        "system_uptime_display": system_uptime_display,
        "history_labels": json.dumps(history_labels),
        "history_pages": json.dumps(history_pages),
        "history_has_data": len(history_labels) > 0,
    }
    return render(request, "devices/printer_detail.html", context)


def printer_report(request, printer_id):
    """
    Export a per-printer report (CSV) with the last 30 days of history
    plus key predictive analytics fields for further analysis.
    """
    printer = get_object_or_404(Printer, pk=printer_id)

    # Window for the detailed history in the report
    start_date = date.today() - timedelta(days=30)
    end_date = date.today()

    daily_stats = (
        PrinterDailyStat.objects.filter(printer=printer, date__gte=start_date)
        .order_by("date")
    )

    # Predictive / summary metrics
    weekly_uptime = calculate_weekly_uptime(printer)
    toner_depletion = predict_toner_depletion(printer)
    maintenance_date = predict_maintenance_date(printer)
    cost_30d = calculate_cost_per_period(printer, start_date, end_date)

    filename = f"printer_{printer.id}_report.csv"
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'

    writer = csv.writer(response)

    # Header block with identity
    writer.writerow(["Printer Report"])
    writer.writerow(["Printer Name", printer.name or printer.ip_address])
    writer.writerow(["IP Address", printer.ip_address])
    writer.writerow(["Model", printer.model_name or ""])
    writer.writerow(["Location", printer.location or ""])
    writer.writerow([])

    # Predictive / summary fields
    writer.writerow(
        ["Weekly Uptime (%)", weekly_uptime if weekly_uptime is not None else "N/A"]
    )
    writer.writerow(
        [
            "Predicted Toner Depletion Date",
            toner_depletion.isoformat() if toner_depletion else "N/A",
        ]
    )
    writer.writerow(
        [
            "Predicted Maintenance Date",
            maintenance_date.isoformat() if maintenance_date else "N/A",
        ]
    )
    writer.writerow(
        ["Estimated Cost (Last 30 Days)", str(cost_30d) if cost_30d is not None else "N/A"]
    )
    writer.writerow([])

    # Per‑day history from PrinterDailyStat
    writer.writerow(
        [
            "Date",
            "Total Pages Printed",
            "Jam Count",
            "Error Count",
            "Uptime Minutes",
            "Idle Minutes",
            "Downtime Minutes",
            "Energy Usage (kWh)",
        ]
    )
    for stat in daily_stats:
        writer.writerow(
            [
                stat.date.isoformat(),
                stat.total_pages_printed,
                stat.jam_count,
                stat.error_count,
                stat.uptime_minutes,
                stat.idle_minutes,
                stat.downtime_minutes,
                (stat.energy_usage_kwh or 0),
            ]
        )

    return response