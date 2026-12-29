"""Unit-Test für die Calendar-Plattform-Registrierung (REQ-Test für den Fix:
Plattform-async_setup_entry erhält async_add_entities und registriert eine
Entity pro Proton-Kalender; REQ-019: dynamisches Nachziehen/Entfernen von
Entities per Coordinator-Listener).

homeassistant.* und httpx sind in der Test-Umgebung nicht installiert und
werden minimale Stubs ersetzt — getestet wird nur die Registrierungslogik.
"""

import asyncio
import dataclasses
import datetime as dt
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


class _StubRemove:
    """Basis für den CalendarEntity-Stub: async_remove nachbilden (REQ-019).

    Klassenattribut statt __init__: ProtonCalendarEntity ruft kein
    super().__init__() auf (in HA üblich).
    """

    removed = False

    async def async_remove(self):
        self.removed = True


class _FakeHass:
    """Minimaler hass: async_create_task sammelt Tasks zum Abwarten."""

    def __init__(self):
        self.tasks = []

    def async_create_task(self, coro):
        task = asyncio.get_running_loop().create_task(coro)
        self.tasks.append(task)
        return task


class _FakeCoordinator:
    """Minimaler DataUpdateCoordinator-Ersatz: Listener-Registrierung."""

    def __init__(self, data, hass=None):
        self.data = data
        self.hass = hass if hass is not None else _FakeHass()
        self.listeners = []
        self.refreshes = 0

    async def async_request_refresh(self):
        self.refreshes += 1

    def async_add_listener(self, callback):
        self.listeners.append(callback)
        return lambda: self.listeners.remove(callback)

    def fire_refresh(self, data):
        """Refresh simulieren: Daten setzen und alle Listener aufrufen."""
        self.data = data
        for callback in list(self.listeners):
            callback()


@pytest.fixture()
def ha_stubs(monkeypatch):
    """Minimale Stub-Module für homeassistant.* und httpx installieren."""
    # httpx (nur Namen, die beim Import/Zuruf gebraucht werden)
    httpx = _module("httpx", HTTPError=type("HTTPError", (Exception,), {}))

    # homeassistant-Basispakete
    ha = _module("homeassistant")
    components = _module("homeassistant.components")
    # HINWEIS: Echte Dataclass — die Integration ruft dataclasses.fields()
    # darauf auf (Feld-Filter gegen HA-Versionsdrift, REQ-022). all_day ist
    # seit HA 2026.12 kein Feld mehr (TypeError beim Entity-Add).
    @dataclasses.dataclass
    class _StubCalendarEvent:
        start: object
        end: object
        summary: str | None = None
        description: str | None = None
        location: str | None = None
        uid: str = ""
        rrule: str | None = None

    # HINWEIS: Features kommen aus CalendarEntityFeature (seit HA 2022.11),
    # nicht von CalendarEntity.Feature (existiert nicht).
    ha_components_calendar = _module(
        "homeassistant.components.calendar",
        CalendarEvent=_StubCalendarEvent,
        CalendarEntityFeature=SimpleNamespace(
            CREATE_EVENT=1, UPDATE_EVENT=2, DELETE_EVENT=4
        ),
    )
    ha_components_calendar.CalendarEntity = type("CalendarEntity", (_StubRemove,), {})

    config_entries = _module(
        "homeassistant.config_entries", ConfigEntry=type("ConfigEntry", (), {})
    )
    ha_const = _module(
        "homeassistant.const", Platform=SimpleNamespace(CALENDAR="calendar")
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
    util_dt = _module("homeassistant.util.dt", UTC=dt.timezone.utc)

    modules = {
        "httpx": httpx,
        "homeassistant": ha,
        "homeassistant.components": components,
        "homeassistant.components.calendar": ha_components_calendar,
        "homeassistant.config_entries": config_entries,
        "homeassistant.const": ha_const,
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


def _calendar_item(cal_id: str, name: str) -> dict:
    return {"calendar": {"calendar_id": cal_id, "name": name}, "events": []}


def _setup(ha_stubs, coordinator):
    """Plattform-Setup mit Test-Harness ausführen, Entities zurückgeben."""
    # HINWEIS: der Coordinator trägt sein eigenes Fake-hass (coordinator.hass) —
    # genau dieses wird für async_create_task benutzt, also hier verwenden.
    hass_obj = coordinator.hass
    hass = SimpleNamespace(
        data={
            "proton_calendar": {
                "entry-1": {"client": object(), "coordinator": coordinator}
            }
        }
    )
    unloaded = []
    entry = SimpleNamespace(
        entry_id="entry-1",
        data={},
        # HINWEIS: async_on_unload registriert Aufräumarbeiten (hier: loggen)
        async_on_unload=lambda callback: unloaded.append(callback),
    )

    registered = []

    # HINWEIS: async_add_entities ist in HA ein sync aufrufbares Callable
    # (plant die Registrierung), daher hier kein async def.
    def async_add_entities(entities):
        registered.extend(entities)

    return hass, entry, hass_obj, registered, async_add_entities, unloaded


async def test_async_setup_entry_registers_one_entity_per_calendar(ha_stubs):
    """Eine Entity pro Proton-Kalender, Registrierung via async_add_entities."""
    coordinator = _FakeCoordinator(
        [
            _calendar_item("cal1", "Privat"),
            _calendar_item("cal2", "Familie"),
        ]
    )
    hass, entry, hass_obj, registered, add_entities, unloaded = _setup(
        ha_stubs, coordinator
    )

    await ha_stubs.async_setup_entry(hass, entry, add_entities)

    assert [e._attr_unique_id for e in registered] == ["proton_cal1", "proton_cal2"]
    assert [e._attr_name for e in registered] == ["Privat", "Familie"]
    assert registered[0]._calendar["calendar_id"] == "cal1"
    # Listener registriert (REQ-019) und über async_on_unload aufgeräumt
    assert len(coordinator.listeners) == 1
    assert len(unloaded) == 1


async def test_component_async_setup_entry_signature(ha_stubs):
    """Komponenten-async_setup_entry nimmt nur (hass, entry) — Regression zum
    TypeError 'missing 1 required positional argument: async_add_entities'."""
    import inspect

    from custom_components.proton_calendar import async_setup_entry

    params = list(inspect.signature(async_setup_entry).parameters)
    assert params == ["hass", "entry"]


async def test_listener_adds_new_calendar_entity(ha_stubs):
    """REQ-019: Neuer Kalender im Refresh → Entity wird nachregistriert."""
    coordinator = _FakeCoordinator(
        [
            _calendar_item("cal1", "Privat"),
            _calendar_item("cal2", "Familie"),
        ]
    )
    hass, entry, hass_obj, registered, add_entities, _ = _setup(ha_stubs, coordinator)

    await ha_stubs.async_setup_entry(hass, entry, add_entities)
    assert len(registered) == 2

    coordinator.fire_refresh(
        [
            _calendar_item("cal1", "Privat"),
            _calendar_item("cal2", "Familie"),
            _calendar_item("cal3", "Neu"),
        ]
    )

    assert len(registered) == 3
    assert registered[-1]._attr_unique_id == "proton_cal3"
    assert registered[-1]._attr_name == "Neu"


async def test_listener_removes_deleted_calendar_entity(ha_stubs):
    """REQ-019: Verschwindet ein Kalender, wird seine Entity entfernt."""
    coordinator = _FakeCoordinator(
        [
            _calendar_item("cal1", "Privat"),
            _calendar_item("cal2", "Familie"),
        ]
    )
    hass, entry, hass_obj, registered, add_entities, _ = _setup(ha_stubs, coordinator)

    await ha_stubs.async_setup_entry(hass, entry, add_entities)
    assert len(registered) == 2

    coordinator.fire_refresh([_calendar_item("cal1", "Privat")])
    # async_remove läuft als Task — abwarten
    await asyncio.gather(*hass_obj.tasks)

    assert registered[0].removed is False
    assert registered[1].removed is True


async def test_async_unload_entry_closes_client(ha_stubs):
    """REQ-021: Unload koppelt Plattform ab und schließt den HTTP-Client."""
    from custom_components.proton_calendar import async_unload_entry

    class _Client:
        def __init__(self):
            self.closed = False

        async def aclose(self):
            self.closed = True

    client = _Client()
    calls = {}

    async def fake_unload_platforms(entry, platforms):
        calls['platforms'] = list(platforms)
        return True

    hass = SimpleNamespace(
        data={
            'proton_calendar': {
                'entry-1': {'client': client, 'coordinator': object()}
            }
        },
        config_entries=SimpleNamespace(async_unload_platforms=fake_unload_platforms),
    )
    entry = SimpleNamespace(entry_id='entry-1', data={})

    assert await async_unload_entry(hass, entry) is True
    assert calls['platforms'] == ['calendar']
    assert client.closed is True
    assert 'entry-1' not in hass.data['proton_calendar']


async def test_component_setup_forwards_platforms(ha_stubs):
    """REQ-021: Regression — ohne async_forward_entry_setups lädt HA die
    Plattform calendar.py nie (Entities erscheinen dann nicht, auch nach
    Reload/Neustart nicht)."""
    import inspect

    from custom_components.proton_calendar import async_setup_entry

    src = inspect.getsource(async_setup_entry)
    assert 'async_forward_entry_setups' in src


async def test_to_calendar_event_timed(ha_stubs):
    """REQ-022: Termin-Event → datetime-Start/Ende, kein all_day-Argument."""
    from custom_components.proton_calendar import ProtonCalendarEntity

    entity = ProtonCalendarEntity(
        _FakeCoordinator([]), object(), {"calendar_id": "c1", "name": "X"}, []
    )
    ev = entity._to_calendar_event({
        "uid": "u1", "title": "Termin", "description": None, "location": None,
        "start_ms": 1767225600000, "end_ms": 1767229200000,
        "all_day": False, "recurrence_rule": None,
    })
    assert ev.summary == "Termin"
    assert isinstance(ev.start, dt.datetime)
    assert isinstance(ev.end, dt.datetime)
    assert ev.start.utcoffset() == dt.timedelta(0)


async def test_to_calendar_event_all_day(ha_stubs):
    """REQ-022: All-Day-Event → date-Start/Ende (kein all_day-Argument)."""
    from custom_components.proton_calendar import ProtonCalendarEntity

    entity = ProtonCalendarEntity(
        _FakeCoordinator([]), object(), {"calendar_id": "c1", "name": "X"}, []
    )
    ev = entity._to_calendar_event({
        "uid": "u2", "title": "Ganztag", "description": None, "location": None,
        "start_ms": 1767225600000, "end_ms": 1767312000000,
        "all_day": True, "recurrence_rule": "FREQ=WEEKLY",
    })
    assert isinstance(ev.start, dt.date) and not isinstance(ev.start, dt.datetime)
    assert isinstance(ev.end, dt.date) and not isinstance(ev.end, dt.datetime)
    assert ev.rrule == "FREQ=WEEKLY"


async def test_to_calendar_event_filters_unknown_fields(ha_stubs):
    """REQ-022: Felder, die die HA-Dataclass nicht kennt, werden gefiltert."""
    import custom_components.proton_calendar as integration_mod

    @dataclasses.dataclass
    class _NarrowEvent:
        start: object
        end: object
        summary: str | None = None

    monkey = pytest.MonkeyPatch()
    monkey.setattr(integration_mod, "CalendarEvent", _NarrowEvent)
    try:
        from custom_components.proton_calendar import ProtonCalendarEntity

        entity = ProtonCalendarEntity(
            _FakeCoordinator([]), object(), {"calendar_id": "c1", "name": "X"}, []
        )
        ev = entity._to_calendar_event({
            "uid": "u3", "title": "X", "description": None, "location": None,
            "start_ms": 1767225600000, "end_ms": 1767229200000,
            "all_day": False, "recurrence_rule": "FREQ=DAILY",
        })
        assert ev.summary == "X"
        assert not hasattr(ev, "rrule")
    finally:
        monkey.undo()


class _FakeResponse:
    """Minimaler httpx-Response-Ersatz für die Write-Pfad-Tests."""

    def __init__(self, status=200, payload=None):
        self.status = status
        self._payload = payload or {}

    def raise_for_status(self):
        if self.status >= 400:
            raise AssertionError(f"HTTP {self.status}")

    def json(self):
        return self._payload


class _FakeClient:
    """Fängt POST/DELETE-Calls der Write-Methoden ein."""

    def __init__(self):
        self.posts = []
        self.deletes = []

    async def post(self, path, json=None):
        self.posts.append({"path": path, "payload": json})
        return _FakeResponse(200, {"local_id": "local-1"})

    async def delete(self, path):
        self.deletes.append({"path": path})
        return _FakeResponse(200)


async def test_create_event_with_kwargs(ha_stubs):
    """REQ-025: async_create_event nimmt RFC-5545-kwargs (HA-2026-API)."""
    import datetime as dtm
    from custom_components.proton_calendar import ProtonCalendarEntity

    client = _FakeClient()
    entity = ProtonCalendarEntity(
        _FakeCoordinator([]), client, {"calendar_id": "c1", "name": "X"}, []
    )
    await entity.async_create_event(
        summary="Testtermin",
        dtstart=dtm.datetime(2026, 12, 28, 10, 0, tzinfo=dtm.timezone.utc),
        dtend=dtm.datetime(2026, 12, 28, 11, 0, tzinfo=dtm.timezone.utc),
        description="Beschreibung",
        location="Wohnzimmer",
    )
    assert len(client.posts) == 1
    payload = client.posts[0]["payload"]
    assert payload["title"] == "Testtermin"
    assert payload["description"] == "Beschreibung"
    assert payload["location"] == "Wohnzimmer"
    assert payload["all_day"] is False
    assert payload["start_ms"] == 1798452000000  # 2026-12-28T10:00Z
    assert payload["end_ms"] == 1798455600000  # 2026-12-28T11:00Z
    assert payload["recurrence_rule"] is None


async def test_create_event_all_day(ha_stubs):
    """REQ-025: date-dtstart → all_day=True, Mitternacht UTC."""
    import datetime as dtm
    from custom_components.proton_calendar import ProtonCalendarEntity

    client = _FakeClient()
    entity = ProtonCalendarEntity(
        _FakeCoordinator([]), client, {"calendar_id": "c1", "name": "X"}, []
    )
    await entity.async_create_event(
        summary="Ganztag",
        dtstart=dtm.date(2026, 12, 28),
        dtend=dtm.date(2026, 12, 29),
    )
    payload = client.posts[0]["payload"]
    assert payload["all_day"] is True
    assert payload["start_ms"] == 1798416000000  # 2026-12-28T00:00Z
    assert payload["end_ms"] == 1798502400000  # 2026-12-29T00:00Z


async def test_update_event_deletes_then_creates(ha_stubs):
    """REQ-025: async_update_event (dict) → DELETE + POST."""
    import datetime as dtm
    from custom_components.proton_calendar import ProtonCalendarEntity

    client = _FakeClient()
    entity = ProtonCalendarEntity(
        _FakeCoordinator([]), client, {"calendar_id": "c1", "name": "X"}, []
    )
    await entity.async_update_event(
        "event-uid-1",
        {
            "summary": "Geändert",
            "dtstart": dtm.datetime(2026, 12, 28, 12, 0, tzinfo=dtm.timezone.utc),
            "dtend": dtm.datetime(2026, 12, 28, 13, 0, tzinfo=dtm.timezone.utc),
        },
        recurrence_id=None,
        recurrence_range="THIS",
    )
    assert [d["path"] for d in client.deletes] == ["/api/events/event-uid-1"]
    assert len(client.posts) == 1
    assert client.posts[0]["payload"]["title"] == "Geändert"


async def test_delete_event_accepts_recurrence_kwargs(ha_stubs):
    """REQ-025: async_delete_event akzeptiert Recurrence-Argumente."""
    from custom_components.proton_calendar import ProtonCalendarEntity

    client = _FakeClient()
    entity = ProtonCalendarEntity(
        _FakeCoordinator([]), client, {"calendar_id": "c1", "name": "X"}, []
    )
    await entity.async_delete_event("event-uid-2", recurrence_id="rec-1", recurrence_range="THIS")
    assert [d["path"] for d in client.deletes] == ["/api/events/event-uid-2"]


async def test_create_event_triggers_instant_sync(ha_stubs):
    """REQ-026: Nach dem Create wird POST /api/sync im Hintergrund gefeuert."""
    import asyncio as aio
    import datetime as dtm
    from custom_components.proton_calendar import ProtonCalendarEntity

    client = _FakeClient()
    coordinator = _FakeCoordinator([])
    entity = ProtonCalendarEntity(
        coordinator, client, {"calendar_id": "c1", "name": "X"}, []
    )
    await entity.async_create_event(
        summary="Sofort",
        dtstart=dtm.datetime(2026, 12, 28, 10, 0, tzinfo=dtm.timezone.utc),
        dtend=dtm.datetime(2026, 12, 28, 11, 0, tzinfo=dtm.timezone.utc),
    )
    # Hintergrund-Task abwarten (async_create_task sammelt sie im Fake-hass)
    await aio.gather(*coordinator.hass.tasks)
    assert client.posts[0]["path"] == "/api/calendars/c1/events"
    assert client.posts[-1]["path"] == "/api/sync"


async def test_delete_event_triggers_instant_sync(ha_stubs):
    """REQ-026: Nach dem Delete wird POST /api/sync gefeuert."""
    import asyncio as aio
    from custom_components.proton_calendar import ProtonCalendarEntity

    client = _FakeClient()
    coordinator = _FakeCoordinator([])
    entity = ProtonCalendarEntity(
        coordinator, client, {"calendar_id": "c1", "name": "X"}, []
    )
    await entity.async_delete_event("event-uid-9")
    await aio.gather(*coordinator.hass.tasks)
    assert [d["path"] for d in client.deletes] == ["/api/events/event-uid-9"]
    assert [p["path"] for p in client.posts] == ["/api/sync"]


async def test_sync_service_is_no_longer_noop(ha_stubs):
    """REQ-026: Regression — der sync-Service postet /api/sync (kein Stub mehr)."""
    import inspect

    from custom_components.proton_calendar import async_setup_entry

    src = inspect.getsource(async_setup_entry)
    assert "/api/sync" in src
    assert "lambda call: None" not in src
