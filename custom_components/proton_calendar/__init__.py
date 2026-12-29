"""Proton Calendar — HA-Integration (dünner Client des proton-calendar-Add-ons).

Stellt jeden Proton-Kalender als HA ``calendar``-Entity bereit (anzeige- und
editierbar via Calendar Card Pro). Events werden über das lokale REST-API
des Add-ons gelesen/geschrieben; das Add-on synchronisiert bidirektional
(E2E) mit Proton.
"""

from __future__ import annotations

import dataclasses
import logging
from datetime import date, datetime, time as dt_time, timedelta

import httpx
# CHANGED: CalendarEntity.Feature does not exist — features come from CalendarEntityFeature
from homeassistant.components.calendar import (
    CalendarEntity,
    CalendarEntityFeature,
    CalendarEvent,
)
from homeassistant.config_entries import ConfigEntry
# CHANGED: Platform-Import für das Plattform-Forwarding (calendar.py laden)
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import CONF_ADDON_URL, CONF_API_TOKEN, DOMAIN

log = logging.getLogger(__name__)

SCAN_INTERVAL = timedelta(minutes=5)

# CHANGED: Plattform-Liste für Forwarding/Unload — ohne Forwarding lädt HA
# calendar.py nie (dort liegt die Entity-Registrierung, REQ-019-Listener).
PLATFORMS: list[Platform] = [Platform.CALENDAR]


async def async_setup_entry(
    # CHANGED: Signatur auf (hass, entry) korrigiert — HA ruft die Komponenten-
    # async_setup_entry ohne async_add_entities auf; Entities registriert jetzt
    # calendar.py (Plattform-Ebene).
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Config-Entry einrichten: Client + Coordinator vorbereiten."""
    url = entry.data[CONF_ADDON_URL]
    token = entry.data[CONF_API_TOKEN]
    client = httpx.AsyncClient(
        base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=30
    )

    async def _fetch() -> list[dict]:
        try:
            cals = (await client.get("/api/calendars")).raise_for_status().json()
        except httpx.HTTPError as e:
            raise UpdateFailed(f"Add-on nicht erreichbar: {e}") from e
        out = []
        for c in cals:
            events = (
                await client.get(f"/api/calendars/{c['calendar_id']}/events")
            ).raise_for_status().json()
            out.append({"calendar": c, "events": events})
        return out

    coordinator = DataUpdateCoordinator(
        hass, log, name=DOMAIN, update_method=_fetch, update_interval=SCAN_INTERVAL
    )
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "client": client,
        "coordinator": coordinator,
    }

    # CHANGED: sync-Service implementiert (war No-op-Stub, REQ-026) — stößt
    # bei allen Entries POST /api/sync am Add-on an (sofortige Synchronisation
    # statt Wartezeit bis zum nächsten stündlichen Sync-Lauf).
    async def handle_sync(call) -> None:
        for data in hass.data.get(DOMAIN, {}).values():
            client = data.get("client")
            if client is None:
                continue
            try:
                resp = await client.post("/api/sync")
                resp.raise_for_status()
            except httpx.HTTPError as e:
                log.warning("Sofort-Sync fehlgeschlagen: %s", e)

    hass.services.async_register(DOMAIN, "sync", handle_sync)

    # CHANGED: Plattform-Forwarding ergänzt — ohne diesen Aufruf lädt HA
    # calendar.py nie (dort liegt die Entity-Registrierung, REQ-019-Listener).
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Entry entladen: Plattform abkoppeln, HTTP-Client schließen."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        data = hass.data[DOMAIN].pop(entry.entry_id)
        await data["client"].aclose()
    return unload_ok


class ProtonCalendarEntity(CalendarEntity):
    """Eine HA-Kalender-Entity pro Proton-Kalender (volle CRUD-Unterstützung)."""

    _attr_has_entity_name = True
    # CHANGED: CalendarEntityFeature instead of nonexistent CalendarEntity.Feature
    _attr_supported_features = (
        CalendarEntityFeature.CREATE_EVENT
        | CalendarEntityFeature.UPDATE_EVENT
        | CalendarEntityFeature.DELETE_EVENT
    )

    def __init__(self, coordinator, client: httpx.AsyncClient, calendar: dict, events: list[dict]):
        self.coordinator = coordinator
        self._client = client
        self._calendar = calendar
        self._attr_unique_id = f"proton_{calendar['calendar_id']}"
        self._attr_name = calendar.get("name") or calendar["calendar_id"]
        self._events = events

    @property
    def event(self) -> CalendarEvent | None:
        """Nächstes anstehendes Event (für HA-Anzeige)."""
        now = dt_util.utcnow()
        upcoming = [
            e for e in self._events
            if datetime.fromtimestamp(e["end_ms"] / 1000, dt_util.UTC) >= now
        ]
        if not upcoming:
            return None
        e = min(upcoming, key=lambda x: x["start_ms"])
        return self._to_calendar_event(e)

    async def async_update(self) -> None:
        await self.coordinator.async_request_refresh()
        for item in self.coordinator.data:
            if item["calendar"]["calendar_id"] == self._calendar["calendar_id"]:
                self._events = item["events"]

    def _to_calendar_event(self, e: dict) -> CalendarEvent:
        # CHANGED: HA 2026.12 kennt kein all_day-Argument mehr (TypeError beim
        # Entity-Add → Entity unavailable). All-day zeigt sich über date- statt
        # datetime-Werte; unbekannte Felder werden gegen dataclasses.fields
        # gefiltert (robust gegen HA-Versionsdrift).
        start = datetime.fromtimestamp(e["start_ms"] / 1000, dt_util.UTC)
        end = datetime.fromtimestamp(e["end_ms"] / 1000, dt_util.UTC)
        all_day = bool(e.get("all_day", False))
        candidates = {
            "uid": e.get("uid") or "",
            "summary": e["title"],
            "description": e.get("description"),
            "location": e.get("location"),
            "start": start.date() if all_day else start,
            "end": end.date() if all_day else end,
            "rrule": e.get("recurrence_rule"),
        }
        field_names = {f.name for f in dataclasses.fields(CalendarEvent)}
        return CalendarEvent(
            **{k: v for k, v in candidates.items() if k in field_names and v is not None}
        )

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        start_ms = int(start_date.timestamp() * 1000)
        end_ms = int(end_date.timestamp() * 1000)
        resp = await self._client.get(
            f"/api/calendars/{self._calendar['calendar_id']}/events",
            params={"start_ms": start_ms, "end_ms": end_ms},
        )
        resp.raise_for_status()
        return [self._to_calendar_event(e) for e in resp.json()]

    # --- CRUD (Calendar Card Pro / HA-Dashboard ruft diese auf) ---

    @staticmethod
    def _to_epoch_ms(value: datetime | date) -> int:
        """date|datetime → epoch-ms (naive datetimes als HA-Local interpretiert)."""
        # CHANGED: HA-Write-API liefert dtstart/dtend als date oder datetime
        if isinstance(value, datetime):
            dt_ = value if value.tzinfo else dt_util.as_utc(value)
        else:
            dt_ = datetime.combine(value, dt_time.min, tzinfo=dt_util.UTC)
        return int(dt_.timestamp() * 1000)

    async def _trigger_addon_sync(self) -> None:
        """Sofort-Sync: Add-on-Sync im Hintergrund anstoßen (REQ-026)."""
        try:
            resp = await self._client.post("/api/sync")
            resp.raise_for_status()
        except httpx.HTTPError as e:
            log.warning("Sofort-Sync fehlgeschlagen: %s", e)

    async def async_create_event(self, **kwargs) -> None:
        """Neues Event an das Add-on → Sync zu Proton (RFC-5545-Felder als kwargs)."""
        # CHANGED: Signatur auf HA-2026-API (kwargs) umgestellt — vorher
        # CalendarEvent-Objekt, dadurch TypeError → „unknown error" im Frontend.
        all_day = not isinstance(kwargs["dtstart"], datetime)
        payload = {
            "title": kwargs.get("summary"),
            "description": kwargs.get("description"),
            "location": kwargs.get("location"),
            "start_ms": self._to_epoch_ms(kwargs["dtstart"]),
            "end_ms": self._to_epoch_ms(kwargs["dtend"]),
            "all_day": all_day,
            "recurrence_rule": str(kwargs["rrule"]) if kwargs.get("rrule") else None,
        }
        resp = await self._client.post(
            f"/api/calendars/{self._calendar['calendar_id']}/events", json=payload
        )
        resp.raise_for_status()
        # CHANGED: Sofort-Sync im Hintergrund anstoßen (REQ-026) — Upload in
        # Sekunden statt bis zu 1 h nach dem nächsten Sync-Lauf.
        self.coordinator.hass.async_create_task(self._trigger_addon_sync())
        await self.coordinator.async_request_refresh()

    async def async_update_event(
        self, uid: str, event: dict, recurrence_id=None, recurrence_range=None
    ) -> None:
        """Update — aktuell über Delete+Create am Add-on (Rekey-Pfad UNSURE)."""
        # UNSURE: serverseitiger Rekey mit Session-Key ist im Client noch nicht
        # freigegeben (see client.py upsert_event) — daher Delete+Create.
        # CHANGED: event ist ein dict (HA-2026-API), Felder == Create-kwargs.
        await self._client.delete(f"/api/events/{uid}")
        await self.async_create_event(**event)

    async def async_delete_event(
        self, uid: str, recurrence_id=None, recurrence_range=None
    ) -> None:
        # CHANGED: Recurrence-Argumente akzeptiert (HA-API); instanzgenaues
        # Löschen von Serienterminen wird nicht unterstützt → ganzer Termin.
        await self._client.delete(f"/api/events/{uid}")
        # CHANGED: Sofort-Sync im Hintergrund anstoßen (REQ-026).
        self.coordinator.hass.async_create_task(self._trigger_addon_sync())
        await self.coordinator.async_request_refresh()
