"""SyncEngine — 1:1 Port der Kotlin-Referenz (proton-calendar-local-sync :core).

Bidirektionale Sync-Logik, zustandslos, vollständig unit-testbar.
Regeln (aus SyncEngine.kt übernommen):
- Remote-Event ohne Mapping  → CreateLocal
- Lokales Event ohne Mapping → CreateRemote
- Mapping vorhanden, remote neuer (oder Konflikt, Resolver entscheidet) → UpdateLocal
- Mapping vorhanden, lokal neuer  → UpdateRemote
- Remote-Event gelöscht (Tombstone) → DeleteLocal
- Lokales Event gelöscht, Mapping vorhanden → DeleteRemote
- Mapping vorhanden, beide unverändert → keine Operation
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from proton_calendar_sync.models import LocalEvent, ProtonEvent


class Side(Enum):
    REMOTE = "remote"
    LOCAL = "local"


def resolve_conflict(remote: ProtonEvent, local: LocalEvent) -> Side:
    """Last-Write-Wins: größere modified-Zeit gewinnt; Gleichstand → REMOTE (Proton = Source of Truth)."""
    return Side.REMOTE if remote.modified_ms >= local.modified_ms else Side.LOCAL


def event_differs(remote: ProtonEvent, local: LocalEvent) -> bool:
    """Prüft, ob sich die sync-relevanten Felder unterscheiden (Listenreihenfolge ignoriert)."""
    return (
        remote.summary != local.title
        or remote.description != local.description
        or remote.location != local.location
        or remote.start_ms != local.start_ms
        or remote.end_ms != local.end_ms
        or remote.all_day != local.all_day
        or remote.recurrence_rule != local.recurrence_rule
        or sorted(remote.exdates_ms) != sorted(local.exdates_ms)
        or sorted(remote.reminders_minutes) != sorted(local.reminders_minutes)
        or sorted(remote.attendees) != sorted(local.attendees)
        or remote.availability != local.availability
    )


@dataclass
class CreateLocal:
    event: ProtonEvent


@dataclass
class UpdateLocal:
    local_id: str
    event: ProtonEvent


@dataclass
class DeleteLocal:
    local_id: str


@dataclass
class CreateRemote:
    event: LocalEvent


@dataclass
class UpdateRemote:
    proton_uid: str
    event: LocalEvent


@dataclass
class DeleteRemote:
    proton_uid: str


SyncOperation = CreateLocal | UpdateLocal | DeleteLocal | CreateRemote | UpdateRemote | DeleteRemote


@dataclass
class SyncPlan:
    operations: list[SyncOperation]

    def __bool__(self) -> bool:
        return bool(self.operations)


def plan_sync(
    remote_events: list[ProtonEvent],
    local_events: list[LocalEvent],
    mappings: dict[str, SyncMapping],
) -> SyncPlan:
    """Erzeugt den Sync-Plan aus Remote-Events, lokalen Events und bestehenden Mappings."""
    remote_by_uid = {e.uid: e for e in remote_events}
    local_by_id = {e.local_id: e for e in local_events if e.local_id is not None}
    mapped_local_ids = {m.local_id for m in mappings.values()}

    ops: list[SyncOperation] = []

    # 1) Serverseitige Events
    for remote in remote_events:
        mapping = mappings.get(remote.uid)
        if mapping is None:
            if not remote.deleted:
                ops.append(CreateLocal(remote))
            continue
        local = local_by_id.get(mapping.local_id)
        if remote.deleted:
            if local is not None:
                ops.append(DeleteLocal(mapping.local_id))
        elif local is None:
            ops.append(DeleteRemote(remote.uid))
        else:
            remote_changed = remote.modified_ms > mapping.remote_modified_at_sync
            local_changed = local.modified_ms > mapping.local_modified_at_sync
            if remote_changed and local_changed and event_differs(remote, local):
                if resolve_conflict(remote, local) == Side.REMOTE:
                    ops.append(UpdateLocal(mapping.local_id, remote))
                else:
                    ops.append(UpdateRemote(remote.uid, local))
            elif remote_changed and event_differs(remote, local):
                ops.append(UpdateLocal(mapping.local_id, remote))
            elif local_changed and event_differs(remote, local):
                ops.append(UpdateRemote(remote.uid, local))

    # 2) Lokale Events ohne Mapping → zu Proton hochladen
    for local in local_events:
        if local.local_id is not None and local.local_id not in mapped_local_ids:
            ops.append(CreateRemote(local))

    return SyncPlan(operations=ops)
