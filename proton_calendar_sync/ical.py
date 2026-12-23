"""iCal-VEVENT Parser/Writer — Port von ICalEventParser.kt / ICalEventWriter.kt.

Minimaler RFC-5545-Parser wie in der Kotlin-Referenz: Line-Unfolding, UID,
SUMMARY, DESCRIPTION, LOCATION, DTSTART/DTEND (UTC-Z / TZID / all-day DATE),
RRULE, EXDATE (mehrere Zeilen + kommagetrennt), VALARM (TRIGGER -PTnM →
Remind-Minuten), TRANSP (→ availability).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc


class ICalError(Exception):
    """Ungültiger iCal-Text."""


@dataclass
class Prop:
    name: str
    params: dict[str, str]
    value: str


@dataclass
class ParsedEvent:
    uid: str
    summary: str
    start_ms: int
    end_ms: int
    all_day: bool
    description: str | None = None
    location: str | None = None
    recurrence_rule: str | None = None
    exdates_ms: list[int] = field(default_factory=list)
    reminders_minutes: list[int] = field(default_factory=list)
    availability: int = 0  # 0=busy, 1=free


def _to_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def unfold(text: str) -> list[str]:
    """Zeilen-Entfaltung: Folgezeilen beginnen mit Leerzeichen/Tab."""
    out: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if (raw.startswith(" ") or raw.startswith("\t")) and out:
            out[-1] += raw[1:]
        else:
            out.append(raw)
    return [line for line in out if line.strip()]


def parse_prop(line: str) -> Prop | None:
    """\"NAME;PARAM=VAL;PARAM2=V2:value\" → Prop (Escapes bleiben erhalten)."""
    colon = -1
    in_quote = False
    for i, c in enumerate(line):
        if c == '"':
            in_quote = not in_quote
        elif c == ":" and not in_quote:
            colon = i
            break
    if colon <= 0:
        return None
    head, value = line[:colon], line[colon + 1 :]
    parts = head.split(";")
    name = parts[0].upper()
    params: dict[str, str] = {}
    for p in parts[1:]:
        eq = p.find("=")
        if eq > 0:
            params[p[:eq].upper()] = p[eq + 1 :].strip('"')
    return Prop(name, params, value)


def _parse_dt_value(value: str, tz: timezone, value_param: str | None) -> tuple[int, bool]:
    """\"20240101T120000Z\" (UTC), \";TZID=Europe/Berlin:...\" oder DATE \"20240101\" → (ms, all_day)."""
    value = value.strip()
    is_date = (value_param or "").upper() == "DATE" or ("T" not in value and len(value) == 8)
    if is_date:
        dt = datetime.strptime(value, "%Y%m%d").replace(tzinfo=UTC)
        return _to_ms(dt), True
    if value.endswith("Z"):
        dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        return _to_ms(dt), False
    dt = datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=tz)
    return _to_ms(dt), False


def parse_vevent(ical_text: str, default_tz: timezone = UTC) -> ParsedEvent:
    """Parst einen VEVENT aus dem iCal-Text (rohe Felder)."""
    lines = unfold(ical_text)
    in_event = False
    props: list[Prop] = []
    alarms: list[list[Prop]] = []
    for raw in lines:
        upper = raw.upper()
        if upper == "BEGIN:VEVENT":
            in_event = True
            props = []
            continue
        if upper == "END:VEVENT":
            break
        if upper == "BEGIN:VALARM":
            alarms.append([])
            continue
        if upper == "END:VALARM":
            continue
        p = parse_prop(raw)
        if p is None:
            continue
        if raw.upper().startswith("TRIGGER") or (alarms and not props):
            # Prop gehört zum letzten VALARM-Block
            if alarms:
                alarms[-1].append(p)
        elif in_event:
            props.append(p)
    if not props:
        raise ICalError("Kein VEVENT im iCal-Text gefunden")

    def find(name: str) -> Prop | None:
        return next((p for p in props if p.name == name), None)

    uid = (find("UID").value.strip() if find("UID") else "") or ""
    if not uid:
        raise ICalError("VEVENT ohne UID")
    dtstart = find("DTSTART")
    if dtstart is None:
        # CHANGED: DTSTART optional — Shared Cards haben kein DTSTART,
        # nur UID/SUMMARY/DTSTAMP. Zeit-Felder kommen aus Calendar Cards.
        start_ms, start_all_day = 0, False
    else:
        tz = _tz_from(dtstart.params.get("TZID"), default_tz)
        start_ms, start_all_day = _parse_dt_value(dtstart.value, tz, dtstart.params.get("VALUE"))
    dtend = find("DTEND")
    if dtend is not None:
        end_tz = _tz_from(dtend.params.get("TZID"), default_tz)
        end_ms, end_all_day = _parse_dt_value(dtend.value, end_tz, dtend.params.get("VALUE"))
    else:
        end_ms, end_all_day = start_ms, start_all_day
    all_day = start_all_day or end_all_day
    rrule = find("RRULE").value if find("RRULE") else None
    exdates: list[int] = []
    for p in (x for x in props if x.name == "EXDATE"):
        ex_tz = _tz_from(p.params.get("TZID"), default_tz)
        for v in p.value.split(","):
            try:
                ms, _ = _parse_dt_value(v.strip(), ex_tz, p.params.get("VALUE"))
                exdates.append(ms)
            except ValueError:
                pass
    reminders = [
        parse_trigger(t.value) for a in alarms if (t := next((x for x in a if x.name == "TRIGGER"), None)) is not None
    ]
    transp = find("TRANSP")
    availability = 1 if transp and transp.value.upper() == "TRANSPARENT" else 0
    summary = _unescape(find("SUMMARY").value) if find("SUMMARY") else ""
    description = _unescape(find("DESCRIPTION").value) if find("DESCRIPTION") else None
    location = _unescape(find("LOCATION").value) if find("LOCATION") else None
    return ParsedEvent(
        uid=uid,
        summary=summary,
        description=description,
        location=location,
        start_ms=start_ms,
        end_ms=end_ms,
        all_day=all_day,
        recurrence_rule=rrule,
        exdates_ms=exdates,
        reminders_minutes=[r for r in reminders if r is not None],
        availability=availability,
    )


def _tz_from(tzid: str | None, default: timezone) -> timezone:
    if not tzid:
        return default
    try:
        return ZoneInfo(tzid)  # type: ignore[return-value]
    except Exception:
        return default


def parse_trigger(trigger: str) -> int | None:
    """TRIGGER-Wert \"-PT15M\" / \"-P1D\" / \"PT0S\" → Minuten (negativ = vor Event)."""
    m = re.match(r"^([+-])?P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$", trigger.strip().upper())
    if not m:
        return None
    sign = -1 if m.group(1) == "-" else 1
    days = int(m.group(2) or 0)
    hours = int(m.group(3) or 0)
    mins = int(m.group(4) or 0)
    secs = int(m.group(5) or 0)
    return sign * (days * 24 * 60 + hours * 60 + mins + secs // 60)


def _unescape(s: str) -> str:
    return (
        s.replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
    )


def _escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fmt_utc(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y%m%dT%H%M%SZ")


def _fmt_date(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y%m%d")


def _trigger_of(minutes: int) -> str:
    sign = "-" if minutes < 0 else ""
    abs_m = abs(minutes)
    days = abs_m // (24 * 60)
    hours = (abs_m % (24 * 60)) // 60
    mins = abs_m % 60
    out = sign + "P"
    if days > 0:
        out += f"{days}D"
    if hours > 0 or mins > 0 or (days == 0 and abs_m == 0):
        out += "T"
        if hours > 0:
            out += f"{hours}H"
        if mins > 0:
            out += f"{mins}M"
        if hours == 0 and mins == 0 and days == 0:
            out += "0S"
    return out


PRODID = "-//proton-calendar-ha//Proton Calendar HA Sync//EN"


def to_vevent_string(
    *,
    uid: str,
    summary: str,
    description: str | None,
    location: str | None,
    start_ms: int,
    end_ms: int,
    all_day: bool,
    recurrence_rule: str | None,
    exdates_ms: list[int],
    reminders_minutes: list[int],
    modified_ms: int,
    availability: int,
) -> str:
    """Serialisiert ein Event als VCALENDAR mit einem VEVENT (Zeiten UTC).

    Port von ``ICalEventWriter.toVEventString`` — Roundtrip-kompatibel mit
    ``parse_vevent``. Wird für den E2E-Schreibpfad gebraucht (Klartext vor
    Verschlüsselung).
    """
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "BEGIN:VEVENT",
        f"UID:{_escape(uid)}",
        f"DTSTAMP:{_fmt_utc(max(modified_ms, 0))}",
    ]
    if all_day:
        lines += [f"DTSTART;VALUE=DATE:{_fmt_date(start_ms)}", f"DTEND;VALUE=DATE:{_fmt_date(end_ms)}"]
    else:
        lines += [f"DTSTART:{_fmt_utc(start_ms)}", f"DTEND:{_fmt_utc(end_ms)}"]
    lines.append(f"SUMMARY:{_escape(summary)}")
    if description is not None:
        lines.append(f"DESCRIPTION:{_escape(description)}")
    if location is not None:
        lines.append(f"LOCATION:{_escape(location)}")
    if recurrence_rule:
        lines.append(f"RRULE:{recurrence_rule}")
    if exdates_ms:
        lines.append("EXDATE:" + ",".join(_fmt_utc(ms) for ms in exdates_ms))
    lines.append("TRANSP:" + ("TRANSPARENT" if availability == 1 else "OPAQUE"))
    for minutes in reminders_minutes:
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"TRIGGER:{_trigger_of(minutes)}", "END:VALARM"]
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"


def to_shared_signed_string(
    *,
    uid: str,
    start_ms: int,
    end_ms: int,
    all_day: bool,
    recurrence_rule: str | None,
    exdates_ms: list[int],
    modified_ms: int,
    sequence: int = 0,
) -> str:
    """\"Shared signed\"-Card (Type 2): UID, DTSTAMP, DTSTART, DTEND, SEQUENCE, RRULE, EXDATE.

    Port von ``ICalEventWriter.toSharedSignedString`` — die nicht-sensitiven
    Felder, wie die Proton-Clients sie in die signierte Card legen (Summary
    etc. kommen in die verschlüsselte Card).
    """
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "BEGIN:VEVENT",
        f"UID:{_escape(uid)}",
        f"DTSTAMP:{_fmt_utc(max(modified_ms, 0))}",
    ]
    if all_day:
        lines += [f"DTSTART;VALUE=DATE:{_fmt_date(start_ms)}", f"DTEND;VALUE=DATE:{_fmt_date(end_ms)}"]
    else:
        lines += [f"DTSTART:{_fmt_utc(start_ms)}", f"DTEND:{_fmt_utc(end_ms)}"]
    lines.append(f"SEQUENCE:{sequence}")
    if recurrence_rule:
        lines.append(f"RRULE:{recurrence_rule}")
    if exdates_ms:
        lines.append("EXDATE:" + ",".join(_fmt_utc(ms) for ms in exdates_ms))
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"


def to_calendar_card_strings(
    *,
    uid: str,
    modified_ms: int,
    availability: int,
) -> tuple[str, str]:
    """Calendar-Cards (signed, encrypted) — Port von ``toCalendarCardStrings``.

    signed enthält STATUS/TRANSP, encrypted ein leeres COMMENT (privater
    Notiz-Platzhalter), wie im Proton-Calendar-Modell.
    """
    head = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        f"PRODID:{PRODID}\r\n"
        "BEGIN:VEVENT\r\n"
        f"UID:{_escape(uid)}\r\n"
        f"DTSTAMP:{_fmt_utc(max(modified_ms, 0))}\r\n"
    )
    signed = head + (
        "STATUS:CONFIRMED\r\nTRANSP:" + ("TRANSPARENT" if availability == 1 else "OPAQUE") + "\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    encrypted = head + "COMMENT:\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    return signed, encrypted
