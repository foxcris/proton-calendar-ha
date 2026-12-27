"""Calendar-Entity-Plattform für proton_calendar (siehe __init__.py)."""

# CHANGED: Plattform-async_setup_entry ergänzt — HA ruft sie mit
# async_add_entities auf; vorher wurden die Entities fehlerhaft in
# __init__.py registriert (TypeError: missing async_add_entities).
# CHANGED (REQ-019): Coordinator-Listener ergänzt — neue Proton-Kalender
# erscheinen ohne Reload, entfernte Kalender löschen ihre Entity.

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ProtonCalendarEntity
from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Eine Calendar-Entity pro Proton-Kalender registrieren."""
    data = hass.data[DOMAIN][entry.entry_id]
    coordinator = data["coordinator"]
    client = data["client"]

    # Bekannte Kalender: calendar_id -> Entity
    known: dict[str, ProtonCalendarEntity] = {}

    # Initialer Stand beim Setup
    initial = []
    for item in coordinator.data:
        entity = ProtonCalendarEntity(
            coordinator, client, item["calendar"], item["events"]
        )
        known[item["calendar"]["calendar_id"]] = entity
        initial.append(entity)
    async_add_entities(initial)

    # REQ-019: Listener — Abgleich nach jedem Coordinator-Refresh
    def _sync_entities() -> None:
        """Neue Kalender nachregistrieren, entfernte Entities löschen."""
        current_ids = {
            item["calendar"]["calendar_id"] for item in coordinator.data
        }
        new_entities = [
            ProtonCalendarEntity(
                coordinator, client, item["calendar"], item["events"]
            )
            for item in coordinator.data
            if item["calendar"]["calendar_id"] not in known
        ]
        for entity in new_entities:
            known[entity._calendar["calendar_id"]] = entity
        if new_entities:
            async_add_entities(new_entities)
        for cal_id, entity in list(known.items()):
            if cal_id not in current_ids:
                del known[cal_id]
                # Listener ist sync — Entfernung als Task schedulen
                coordinator.hass.async_create_task(entity.async_remove())

    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))
