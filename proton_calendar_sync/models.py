"""Event/calender models — 1:1 port of the Kotlin ``:core`` data classes.

Field semantics match the Android app (see REQUIREMENTS.md of
proton-calendar-local-sync): UTC milliseconds, availability values
identical to CalendarContract (0=busy, 1=free, 2=tentative).
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Werte identisch zu CalendarContract.Events.AVAILABILITY_*
BUSY = 0
FREE = 1
TENTATIVE = 2


@dataclass
class ProtonCalendar:
    """Ein Kalender des Proton-Kontos."""

    id: str
    name: str
    color: str | None = None


@dataclass
class ProtonEvent:
    """Ein Event wie es die Proton-API liefert (Klartext oder E2E-verschlüsselt)."""

    uid: str
    calendar_id: str
    summary: str
    start_ms: int
    end_ms: int
    modified_ms: int
    description: str | None = None
    location: str | None = None
    all_day: bool = False
    recurrence_rule: str | None = None
    exdates_ms: list[int] = field(default_factory=list)
    reminders_minutes: list[int] = field(default_factory=list)
    attendees: list[str] = field(default_factory=list)
    availability: int = BUSY
    deleted: bool = False
    # Serverseitige Event-ID (wire ``ID``); beim Anlegen leer — wird aus der
    # Sync-Antwort gefüllt.
    server_id: str = ""

    def content_fields(self) -> tuple:
        """Sync-relevante Felder (Reihenfolge stabil, Listen sortiert)."""
        return (
            self.summary,
            self.description,
            self.location,
            self.start_ms,
            self.end_ms,
            self.all_day,
            self.recurrence_rule,
            tuple(sorted(self.exdates_ms)),
            tuple(sorted(self.reminders_minutes)),
            tuple(sorted(self.attendees)),
            self.availability,
        )


@dataclass
class LocalEvent:
    """Ein Event im lokalen Kalender-Speicher (in HA: die calendar-Entity)."""

    local_id: str | None
    title: str
    description: str | None
    location: str | None
    start_ms: int
    end_ms: int
    all_day: bool = False
    recurrence_rule: str | None = None
    exdates_ms: list[int] = field(default_factory=list)
    reminders_minutes: list[int] = field(default_factory=list)
    attendees: list[str] = field(default_factory=list)
    modified_ms: int = 0
    availability: int = BUSY


@dataclass
class SyncMapping:
    """Verknüpfung Proton-UID ↔ lokales Event (Konflikterkennung)."""

    proton_uid: str
    local_id: str
    remote_modified_at_sync: int
    local_modified_at_sync: int
    proton_calendar_id: str = ""
