"""Tests für ical.py (VEVENT-Roundtrip) und engine.py — portiert aus den Kotlin-Tests."""

from proton_calendar_sync import ical
from proton_calendar_sync.engine import (
    CreateLocal,
    CreateRemote,
    DeleteLocal,
    DeleteRemote,
    Side,
    UpdateLocal,
    UpdateRemote,
    event_differs,
    plan_sync,
    resolve_conflict,
)
from proton_calendar_sync.models import LocalEvent, ProtonEvent, SyncMapping


def _proton(uid, modified=1000, deleted=False, summary=None, cal="cal-1"):
    return ProtonEvent(
        uid=uid,
        calendar_id=cal,
        summary=summary or f"Event {uid}",
        start_ms=10_000,
        end_ms=20_000,
        modified_ms=modified,
        deleted=deleted,
    )


def _local(lid, modified=1000, title="Event"):
    return LocalEvent(
        local_id=str(lid),
        title=title,
        description=None,
        location=None,
        start_ms=10_000,
        end_ms=20_000,
        modified_ms=modified,
    )


# --- engine tests ---


# REQ-007
def test_remote_new_without_mapping_creates_local():
    plan = plan_sync([_proton("a")], [], {})
    assert isinstance(plan.operations[0], CreateLocal)


# REQ-007
def test_local_new_without_mapping_creates_remote():
    plan = plan_sync([], [_local(1)], {})
    assert isinstance(plan.operations[0], CreateRemote)


# REQ-007
def test_tombstone_deletes_local():
    m = SyncMapping("a", "1", 1000, 1000)
    plan = plan_sync([_proton("a", modified=2000, deleted=True)], [_local(1)], {"a": m})
    assert isinstance(plan.operations[0], DeleteLocal)


# REQ-007
def test_local_deleted_with_mapping_deletes_remote():
    m = SyncMapping("a", "1", 1000, 1000)
    # local event gone, mapping still present
    plan = plan_sync([_proton("a", modified=1000)], [], {"a": m})
    assert isinstance(plan.operations[0], DeleteRemote)


# REQ-007
def test_remote_newer_updates_local():
    m = SyncMapping("a", "1", 1000, 1000)
    plan = plan_sync([_proton("a", modified=2000, summary="Neu")], [_local(1)], {"a": m})
    op = plan.operations[0]
    assert isinstance(op, UpdateLocal) and op.event.summary == "Neu"


# REQ-007
def test_local_newer_updates_remote():
    m = SyncMapping("a", "1", 1000, 1000)
    plan = plan_sync([_proton("a", modified=1000)], [_local(1, modified=2000, title="Lokal neu")], {"a": m})
    op = plan.operations[0]
    assert isinstance(op, UpdateRemote) and op.event.title == "Lokal neu"


# REQ-007
def test_conflict_last_write_wins_remote_on_tie():
    m = SyncMapping("a", "1", 1000, 1000)
    plan = plan_sync([_proton("a", modified=2000, summary="R")], [_local(1, modified=2000, title="L")], {"a": m})
    op = plan.operations[0]
    assert isinstance(op, UpdateLocal)  # Gleichstand → REMOTE


# REQ-007
def test_conflict_local_wins_when_newer():
    m = SyncMapping("a", "1", 1000, 1000)
    plan = plan_sync([_proton("a", modified=2000, summary="R")], [_local(1, modified=3000, title="L")], {"a": m})
    op = plan.operations[0]
    assert isinstance(op, UpdateRemote)


# REQ-007
def test_no_changes_no_ops():
    m = SyncMapping("a", "1", 1000, 1000)
    plan = plan_sync([_proton("a", modified=1000)], [_local(1, modified=1000)], {"a": m})
    assert plan.operations == []


# REQ-007
def test_resolve_conflict_directly():
    r = _proton("x", modified=5)
    local = _local(1, modified=5)
    assert resolve_conflict(r, local) == Side.REMOTE
    assert resolve_conflict(r, _local(1, modified=6)) == Side.LOCAL


# REQ-007
def test_event_differs_ignores_list_order():
    r = _proton("x", summary="Event")
    r.reminders_minutes = [15, 60]
    local = _local(1)
    local.reminders_minutes = [60, 15]
    assert not event_differs(r, local)


# --- ical roundtrip tests ---


def _sample_event_kwargs():
    return dict(
        uid="ev-1@test",
        summary="Zahnarzt, Dr. Schmidt",
        description="Kontrolle\nTermin 2; mit \\ Backslash",
        location="Praxis; Hauptstr. 1",
        start_ms=1_767_789_600_000,  # 2026-01-07T10:00:00Z
        end_ms=1_767_793_200_000,  # 2026-01-07T11:00:00Z
        all_day=False,
        recurrence_rule="FREQ=WEEKLY;BYDAY=WE",
        exdates_ms=[1_768_394_400_000],
        reminders_minutes=[15, 1440],
        modified_ms=1_767_000_000_000,
        availability=1,
    )


# REQ-006
def test_ical_roundtrip_full_event():
    kw = _sample_event_kwargs()
    text = ical.to_vevent_string(**kw)
    parsed = ical.parse_vevent(text)
    assert parsed.uid == kw["uid"]
    assert parsed.summary == kw["summary"]
    assert parsed.description == kw["description"]
    assert parsed.location == kw["location"]
    assert parsed.start_ms == kw["start_ms"]
    assert parsed.end_ms == kw["end_ms"]
    assert parsed.all_day == kw["all_day"]
    assert parsed.recurrence_rule == kw["recurrence_rule"]
    assert parsed.exdates_ms == kw["exdates_ms"]
    assert sorted(parsed.reminders_minutes) == sorted(kw["reminders_minutes"])
    assert parsed.availability == 1  # TRANSPARENT → FREE


# REQ-006
def test_ical_roundtrip_all_day():
    kw = _sample_event_kwargs()
    # all-day: DTSTART/DTEND als DATE (UTC-Mitternacht) serialisiert — 2026-01-06/07 UTC
    kw.update(all_day=True, start_ms=1_767_657_600_000, end_ms=1_767_744_000_000, availability=0)
    parsed = ical.parse_vevent(ical.to_vevent_string(**kw))
    assert parsed.all_day is True
    assert parsed.start_ms == kw["start_ms"]
    assert parsed.end_ms == kw["end_ms"]
    assert parsed.availability == 0


# REQ-006
def test_ical_parse_trigger():
    assert ical.parse_trigger("-PT15M") == -15
    assert ical.parse_trigger("-P1D") == -1440
    assert ical.parse_trigger("PT0S") == 0
    assert ical.parse_trigger("-PT1H30M") == -90


# REQ-006
def test_ical_unfold_and_escapes():
    # RFC 5545: Fortsetzungszeile beginnt mit Leerzeichen — wird beim Unfolding entfernt
    text = "BEGIN:VEVENT\r\nSUMMARY: Lange Über\r\n schreibung\r\nEND:VEVENT\r\n"
    lines = ical.unfold(text)
    assert any("Lange Überschreibung" in line for line in lines)


# REQ-006
def test_shared_signed_string_contains_sequence():
    kw = _sample_event_kwargs()
    text = ical.to_shared_signed_string(
        uid=kw["uid"], start_ms=kw["start_ms"], end_ms=kw["end_ms"], all_day=False,
        recurrence_rule=kw["recurrence_rule"], exdates_ms=kw["exdates_ms"],
        modified_ms=kw["modified_ms"], sequence=3,
    )
    assert "SEQUENCE:3" in text
    parsed = ical.parse_vevent(text)
    assert parsed.recurrence_rule == kw["recurrence_rule"]


# REQ-005
def test_calendar_card_strings():
    signed, encrypted = ical.to_calendar_card_strings(uid="u1", modified_ms=1000, availability=1)
    assert "TRANSP:TRANSPARENT" in signed
    assert "COMMENT:" in encrypted
