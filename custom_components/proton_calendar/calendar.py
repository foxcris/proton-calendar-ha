"""Calendar-Entity-Plattform für proton_calendar (siehe __init__.py)."""

# CHANGED: Plattform-async_setup_entry ergänzt — HA ruft sie mit
# async_add_entities auf; vorher wurden die Entities fehlerhaft in
# __init__.py registriert (TypeError: missing async_add_entities).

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
    async_add_entities(
        ProtonCalendarEntity(
            data["coordinator"], data["client"], item["calendar"], item["events"]
        )
        for item in data["coordinator"].data
    )
