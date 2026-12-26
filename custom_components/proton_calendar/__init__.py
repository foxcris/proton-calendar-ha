"""Proton Calendar — HA-Integration (dünner Client des proton-calendar-Add-ons).

Stellt jeden Proton-Kalender als HA ``calendar``-Entity bereit (anzeige- und
editierbar via Calendar Card Pro). Events werden über das lokale REST-API
des Add-ons gelesen/geschrieben; das Add-on synchronisiert bidirektional
(E2E) mit Proton.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

import httpx
# CHANGED: CalendarEntity.Feature does not exist — features come from CalendarEntityFeature
from homeassistant.components.calendar import (
    CalendarEntity,
    CalendarEntityFeature,
    CalendarEvent,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import CONF_ADDON_URL, CONF_API_TOKEN, DOMAIN

log = logging.getLogger(__name__)

SCAN_INTERVAL = timedelta(minutes=5)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Config-Entry einrichten: Coordinator + eine Entity pro Proton-Kalender."""
    url = entry.data[CONF_ADDON_URL]
    token = entry.data[CONF_API_TOKEN]
    client = httpx.AsyncClient(
        base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=30
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = client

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

    entities = [
        ProtonCalendarEntity(coordinator, client, item["calendar"], item["events"])
        for item in coordinator.data
    ]
    async_add_entities(entities)

    # Service-Handler für Event-Änderungen (create/update/delete) registrieren
    async def handle_create(call) -> None:
        """calendar.create_event → an Add-on durchreichen."""
        # Wird über die Entity-Methoden abgedeckt (siehe calendar.py)
        pass

    hass.services.async_register(DOMAIN, "sync", lambda call: None)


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
        start = datetime.fromtimestamp(e["start_ms"] / 1000, dt_util.UTC)
        end = datetime.fromtimestamp(e["end_ms"] / 1000, dt_util.UTC)
        return CalendarEvent(
            uid=e.get("uid") or "",
            summary=e["title"],
            description=e.get("description"),
            location=e.get("location"),
            start=start,
            end=end,
            all_day=e.get("all_day", False),
            rrule=e.get("recurrence_rule"),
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

    async def async_create_event(self, event: CalendarEvent) -> None:
        """Neues Event an das Add-on → Sync zu Proton."""
        payload = {
            "title": event.summary,
            "description": event.description,
            "location": event.location,
            "start_ms": int(event.start.timestamp() * 1000),
            "end_ms": int(event.end.timestamp() * 1000),
            "all_day": event.all_day,
            "recurrence_rule": str(event.rrule) if event.rrule else None,
        }
        resp = await self._client.post(
            f"/api/calendars/{self._calendar['calendar_id']}/events", json=payload
        )
        resp.raise_for_status()
        await self.coordinator.async_request_refresh()

    async def async_update_event(
        self, uid: str, event: CalendarEvent
    ) -> None:
        """Update — aktuell über Delete+Create am Add-on (Rekey-Pfad UNSURE)."""
        # UNSURE: serverseitiger Rekey mit Session-Key ist im Client noch nicht
        # freigegeben (see client.py upsert_event) — daher Delete+Create.
        await self._client.delete(f"/api/events/{uid}")
        await self.async_create_event(event)

    async def async_delete_event(self, uid: str) -> None:
        await self._client.delete(f"/api/events/{uid}")
        await self.coordinator.async_request_refresh()
