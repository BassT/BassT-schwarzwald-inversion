"""Deutschen Bericht und ntfy-Versand bauen."""

from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime

from schwarzwald_inversion.locations import WEBCAMS
from schwarzwald_inversion.scoring import DayAssessment, is_foggy, is_sunny
from schwarzwald_inversion.state import Decision
from schwarzwald_inversion.text import german_date, german_number

# ntfy erlaubt höchstens drei Aktionen. Der Rest der Webcams bleibt im Text.
NTFY_ACTION_LIMIT = 3
# Volle Sonne reicht ab etwa 40 % Gesamtbewölkung nicht mehr für „sonnig“
# (sky_quality bleibt unter 0,60). Ab hier heißt der Status bewölkt.
BEWOELKT_AB = 40.0


class NotifyError(Exception):
    """ntfy hat die Meldung nicht angenommen."""


@dataclass
class NtfyMessage:
    title: str
    body: str
    priority: int
    tags: str
    actions: str = ""


def render_messages(days: list[DayAssessment], decision: Decision, *, threshold: int) -> list[NtfyMessage]:
    """Alarm, Status und Entwarnung. Eine Entwarnung hängt zusätzlich an, wenn nötig."""
    if not decision.send:
        return []
    messages: list[NtfyMessage] = []
    inversion = [day for day in days if day.is_inversion]
    if decision.kind == "alert" and inversion:
        messages.append(render_alert(inversion))
    elif decision.kind == "status":
        messages.append(render_status(days, threshold))
    clears = list(decision.clears)
    if clears:
        messages.append(render_all_clear(clears, threshold=threshold))
    return messages


def render_message(days: list[DayAssessment], decision: Decision, *, threshold: int) -> NtfyMessage | None:
    messages = render_messages(days, decision, threshold=threshold)
    return messages[0] if messages else None


def render_all_clear(days: list[DayAssessment], *, threshold: int) -> NtfyMessage:
    """Deutsche Entwarnung. Kein Click und keine Aktionen, damit ein Tippen den Text öffnet."""
    if len(days) == 1:
        intro = f"Entwarnung: {german_date(days[0].date)} ist keine Inversion mehr."
    else:
        labels = ", ".join(german_date(day.date) for day in days)
        intro = f"Entwarnung: {labels} sind keine Inversion mehr."
    lines = [intro, ""]
    for index, day in enumerate(days):
        if index:
            lines.append("")
        lines.extend(_clear_details(day, threshold, with_date=len(days) > 1))
    return NtfyMessage(
        title="Schwarzwald: Entwarnung",
        body="\n".join(lines).rstrip() + "\n",
        priority=4,
        tags="cloud",
    )


def render_alert(days: list[DayAssessment]) -> NtfyMessage:
    count = len(days)
    title_count = "1 Tag" if count == 1 else f"{count} Tage"
    lines = [f"Inversion wahrscheinlich, {title_count}.", ""]
    for index, day in enumerate(days):
        if index:
            lines.append("")
        lines.extend(_day_block(day))
    lines.append("")
    lines.append("Webcams:")
    for label, url in WEBCAMS:
        lines.append(f"- {label}: {url}")
    max_score = max(day.score for day in days)
    return NtfyMessage(
        title="Schwarzwald-Inversion erwartet",
        body="\n".join(lines).rstrip() + "\n",
        priority=4 if max_score >= 80 else 3,
        tags="cloud,sunny",
        actions=webcam_actions(),
    )


def render_status(days: list[DayAssessment], threshold: int) -> NtfyMessage:
    lines = [
        f"Keine Inversionslage über der Schwelle ({threshold}) in den nächsten {len(days)} Tagen.",
        "",
    ]
    for day in days:
        if not day.available:
            lines.append(f"{german_date(day.date)}  keine ausreichenden Daten")
            continue
        lines.append(
            f"{german_date(day.date)}  Score {day.score}/100, {day.ceiling_text}"
        )
    lines.append("")
    lines.append("Erzwungene Statusmeldung.")
    return NtfyMessage(
        title="Schwarzwald: keine Inversion",
        body="\n".join(lines).rstrip() + "\n",
        priority=2,
        tags="cloud",
    )


def render_report(
    days: list[DayAssessment],
    *,
    now: datetime,
    threshold: int,
    warnings: list[str],
) -> str:
    local = now.astimezone(now.tzinfo) if now.tzinfo else now
    stamp = local.strftime("%d.%m.%Y %H:%M")
    lines = [
        f"Schwarzwald-Inversion — {stamp} Europe/Berlin",
        f"Schwelle {threshold}, Mittagsfenster 10–15 Uhr",
    ]
    if warnings:
        lines.append("Hinweise:")
        lines.extend(f"- {warning}" for warning in warnings)
    lines.append("")
    for day in days:
        lines.extend(_report_day(day))
        lines.append("")
    return "\n".join(lines).rstrip()


def render_payload_preview(message: NtfyMessage, *, server: str, topic: str, token: str) -> str:
    target = f"POST {server.rstrip('/')}/{topic}" if topic else "POST (NTFY_TOPIC fehlt)"
    auth = "Authorization: Bearer gesetzt" if token else "Authorization: kein Token"
    lines = [
        "--- ntfy ---",
        target,
        f"Title: {message.title}",
        f"Priority: {message.priority}",
        f"Tags: {message.tags}",
        auth,
    ]
    if message.actions:
        lines.append(f"Actions: {message.actions}")
    lines.extend(["", message.body.rstrip()])
    return "\n".join(lines)


def webcam_actions(webcams: tuple[tuple[str, str], ...] = WEBCAMS) -> str:
    """view-Aktionen für die ersten Webcams. Ein Tippen auf die Meldung selbst bleibt in der App."""
    parts = []
    for label, url in webcams[:NTFY_ACTION_LIMIT]:
        parts.append(f"view, {_action_label(label)}, {url}")
    return "; ".join(parts)


def ntfy_url(server: str, topic: str) -> str:
    return f"{server.rstrip('/')}/{topic.strip('/')}"


def send_ntfy(
    message: NtfyMessage,
    *,
    server: str,
    topic: str,
    token: str,
    opener=urllib.request.urlopen,
    timeout: float = 30,
) -> None:
    if not topic:
        raise NotifyError("NTFY_TOPIC fehlt.")
    request = urllib.request.Request(
        ntfy_url(server, topic),
        data=message.body.encode("utf-8"),
        method="POST",
    )
    request.add_header("Content-Type", "text/plain; charset=utf-8")
    request.add_header("Title", message.title)
    request.add_header("Priority", str(message.priority))
    request.add_header("Tags", message.tags)
    if message.actions:
        request.add_header("Actions", message.actions)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with opener(request, timeout=timeout) as response:
            status = getattr(response, "status", None) or response.getcode()
            response.read()
    except urllib.error.HTTPError as exc:
        raise NotifyError(f"ntfy HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise NotifyError(f"ntfy nicht erreichbar: {exc.reason}") from exc
    if status is not None and int(status) >= 300:
        raise NotifyError(f"ntfy HTTP {status}")


def _clear_details(day: DayAssessment, threshold: int, *, with_date: bool) -> list[str]:
    if day.score < threshold:
        score_line = f"Score {day.score}/100, unter der Schwelle ({threshold})."
    else:
        score_line = f"Score {day.score}/100."
    if with_date:
        score_line = f"{german_date(day.date)}  {score_line}"
    lines = [score_line]
    spots = list(getattr(day, "spots", []) or [])
    valley = next((spot for spot in spots if spot.role == "valley"), None)
    if valley is not None:
        lines.append(_brief_spot(valley, with_label=True))
    heights = sorted(
        (spot for spot in spots if spot.role != "valley"),
        key=lambda spot: spot.elevation_m,
    )
    if heights:
        lines.append("Höhen:")
        lines.extend(f"- {_brief_spot(spot, with_label=True)}" for spot in heights)
    cause = _clear_cause(spots)
    if cause:
        lines.append(cause)
    return lines


def _clear_cause(spots: list) -> str | None:
    valley = next((spot for spot in spots if spot.role == "valley"), None)
    heights = [spot for spot in spots if spot.role != "valley"]
    if valley is not None and not is_foggy(valley):
        return "Das Tal ist nicht grau oder neblig, deshalb keine Inversion."
    if heights and not any(is_sunny(spot) for spot in heights):
        return "Auf den Höhen ist es nicht sonnig, deshalb keine Inversion."
    if spots:
        return "Die Lage erfüllt die Alarmbedingung nicht mehr."
    return None


def _day_block(day: DayAssessment) -> list[str]:
    lines = [
        f"{german_date(day.date)}  Score {day.score}/100",
        f"Nebelobergrenze: {day.ceiling_text}",
    ]
    valley = next((spot for spot in day.spots if spot.role == "valley"), None)
    if valley is not None:
        lines.append(_brief_spot(valley))
    # Jede Höhenlage mit Status, damit hohe Wolken über der Nebelgrenze sichtbar bleiben.
    heights = sorted(
        (spot for spot in day.spots if spot.role != "valley"),
        key=lambda spot: spot.elevation_m,
    )
    if heights:
        lines.append("Höhen:")
        lines.extend(f"- {_brief_spot(spot, with_label=True)}" for spot in heights)
    upper = _upper_line(day)
    if upper:
        lines.append(upper)
    return lines


def _report_day(day: DayAssessment) -> list[str]:
    if not day.available:
        return [f"{german_date(day.date)}  {day.note or 'keine ausreichenden Stundendaten'}"]
    marker = "  Inversion" if day.is_inversion else ""
    lines = [f"{german_date(day.date)}  Score {day.score}/100{marker}"]
    lines.append(
        "  Tal {tal}, Berge {berge}, Temperatur {temp}".format(
            tal=german_number(day.valley_points),
            berge=german_number(day.mountain_points),
            temp=german_number(day.thermal_points),
        )
    )
    lines.append(f"  Nebelobergrenze: {day.ceiling_text}")
    upper = _upper_line(day)
    if upper:
        lines.append(f"  {upper}")
    for spot in day.spots:
        lines.append(_report_spot(spot))
    return lines


def _brief_spot(spot, *, with_label: bool = False) -> str:
    status = f"{_label(spot)}, " if with_label else ""
    return (
        f"{spot.name} ({round(spot.elevation_m)} m): {status}{_temp(spot)}, "
        f"Sonne {_hours(spot)} h, Wolken {_percent(spot.cloud_cover)}, "
        f"tief {_percent(spot.cloud_cover_low)}"
    )


def _report_spot(spot) -> str:
    return (
        f"  {spot.name:<12} {round(spot.elevation_m):>4d} m  {_temp(spot):>7}  "
        f"Sonne {_hours(spot):>4} h  Wolken {_percent(spot.cloud_cover):>5}  "
        f"tief {_percent(spot.cloud_cover_low):>5}  {_label(spot)}"
    )


def _upper_line(day: DayAssessment) -> str | None:
    parts = []
    if day.upper_925 is not None:
        parts.append(f"925 hPa {german_number(day.upper_925)}°C")
    if day.upper_850 is not None:
        parts.append(f"850 hPa {german_number(day.upper_850)}°C")
    if not parts:
        return None
    text = ", ".join(parts) + " über Karlsruhe"
    if day.upper_bonus >= 3 and day.is_inversion:
        text += ", stützt die Inversion"
    return text


def _label(spot) -> str:
    if is_sunny(spot):
        return "sonnig"
    if is_foggy(spot):
        return "Nebel/bedeckt"
    if spot.cloud_cover is not None and spot.cloud_cover >= BEWOELKT_AB:
        return "bewölkt"
    return "wechselnd"


def _action_label(label: str) -> str:
    """Kurzer Button-Text. Komma und Semikolon zerlegen die ntfy-Kopfzeile."""
    short = label.split(",", 1)[0].split(";", 1)[0].strip()
    return short or "Webcam"


def _temp(spot) -> str:
    if spot.temperature_c is None:
        return "k. A."
    return f"{german_number(spot.temperature_c)}°C"


def _hours(spot) -> str:
    if spot.sunshine_hours is None:
        return "k. A."
    return german_number(spot.sunshine_hours)


def _percent(value: float | None) -> str:
    if value is None:
        return "k. A."
    return f"{round(value)} %"
