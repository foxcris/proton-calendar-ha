"""Unit-Test für die Calendar-Plattform-Registrierung (REQ-Test für den Fix:
Plattform-async_setup_entry erhält async_add_entities und registriert eine
Entity pro Proton-Kalender).

homeassistant.* und httpx sind in der Test-Umgebung nicht installiert und
werden minimale Stubs ersetzt — getestet wird nur die Registrierungslogik.
"""

import os
import sys
import types
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _module(name: str, **attrs) -> types.ModuleType:
    """Hilfsfunktion: leeres Modul mit Attributen erzeugen."""
    mod = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(mod, key, value)
    return mod


@pytest.fixture()
def ha_stubs(monkeypatch):
    """Minimale Stub-Module für homeassistant.* und httpx installieren."""
    # httpx (nur Namen, die beim Import/Zuruf gebraucht werden)
    httpx = _module("httpx", HTTPError=type("HTTPError", (Exception,), {}))

    # homeassistant-Basispakete
    ha = _module("homeassistant")
    components = _module("homeassistant.components")
    ha_components_calendar = _module(
        "homeassistant.components.calendar",
        CalendarEvent=type("CalendarEvent", (), {}),
        # HINWEIS: Features kommen aus CalendarEntityFeature (seit HA 2022.11),
        # nicht von CalendarEntity.Feature (existiert nicht).
        CalendarEntityFeature=SimpleNamespace(
            CREATE_EVENT=1, UPDATE_EVENT=2, DELETE_EVENT=4
        ),
    )
    calendar_entity = type("CalendarEntity", (), {})
    ha_components_calendar.CalendarEntity = calendar_entity

    config_entries = _module(
        "homeassistant.config_entries", ConfigEntry=type("ConfigEntry", (), {})
    )
    core = _module("homeassistant.core", HomeAssistant=type("HomeAssistant", (), {}))

    helpers = _module("homeassistant.helpers")
    entity_platform = _module(
        "homeassistant.helpers.entity_platform",
        AddEntitiesCallback=type("AddEntitiesCallback", (), {}),
    )
    update_coordinator = _module(
        "homeassistant.helpers.update_coordinator",
        DataUpdateCoordinator=type("DataUpdateCoordinator", (), {}),
        UpdateFailed=type("UpdateFailed", (Exception,), {}),
    )

    util = _module("homeassistant.util")
    util_dt = _module("homeassistant.util.dt")

    modules = {
        "httpx": httpx,
        "homeassistant": ha,
        "homeassistant.components": components,
        "homeassistant.components.calendar": ha_components_calendar,
        "homeassistant.config_entries": config_entries,
        "homeassistant.core": core,
        "homeassistant.helpers": helpers,
        "homeassistant.helpers.entity_platform": entity_platform,
        "homeassistant.helpers.update_coordinator": update_coordinator,
        "homeassistant.util": util,
        "homeassistant.util.dt": util_dt,
    }
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)
        if "." in name:
            parent = sys.modules.get(name.rsplit(".", 1)[0])
            if parent is not None:
                setattr(parent, name.rsplit(".", 1)[1], mod)

    # Erst nach den Stubs importieren (Modul-Level-Imports der Integration)
    import custom_components.proton_calendar.calendar as calendar_platform

    return calendar_platform


async def test_async_setup_entry_registers_one_entity_per_calendar(ha_stubs):
    """Eine Entity pro Proton-Kalender, Registrierung via async_add_entities."""
    coordinator = SimpleNamespace(
        data=[
            {"calendar": {"calendar_id": "cal1", "name": "Privat"}, "events": []},
            {"calendar": {"calendar_id": "cal2", "name": "Familie"}, "events": []},
        ]
    )
    hass = SimpleNamespace(
        data={
            "proton_calendar": {
                "entry-1": {"client": object(), "coordinator": coordinator}
            }
        }
    )
    entry = SimpleNamespace(entry_id="entry-1", data={})

    registered = []

    # HINWEIS: async_add_entities ist in HA ein sync aufrufbares Callable
    # (plant die Registrierung), daher hier kein async def.
    def async_add_entities(entities):
        registered.extend(entities)

    await ha_stubs.async_setup_entry(hass, entry, async_add_entities)

    assert [e._attr_unique_id for e in registered] == ["proton_cal1", "proton_cal2"]
    assert [e._attr_name for e in registered] == ["Privat", "Familie"]
    assert registered[0]._calendar["calendar_id"] == "cal1"


async def test_component_async_setup_entry_signature(ha_stubs):
    """Komponenten-async_setup_entry nimmt nur (hass, entry) — Regression zum
    TypeError 'missing 1 required positional argument: async_add_entities'."""
    import inspect

    from custom_components.proton_calendar import async_setup_entry

    params = list(inspect.signature(async_setup_entry).parameters)
    assert params == ["hass", "entry"]
