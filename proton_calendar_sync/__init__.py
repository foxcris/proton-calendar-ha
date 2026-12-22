"""proton_calendar_sync — Proton Calendar sync engine for Home Assistant.

Python port of the Kotlin ``:core`` module from ``proton-calendar-local-sync``:
models, SRP auth (v4), OpenPGP E2E crypto, iCal (de)serialization and the
bidirectional sync engine (Last-Write-Wins, tombstones).

Pure logic only — no network, no Android. The HA add-on and the custom
integration build on top of this package.
"""

from proton_calendar_sync import engine, ical, models, srp, cookie_auth, keychain
from proton_calendar_sync.models import (
    BUSY,
    FREE,
    TENTATIVE,
    LocalEvent,
    ProtonCalendar,
    ProtonEvent,
    SyncMapping,
)

__all__ = [
    "BUSY",
    "FREE",
    "TENTATIVE",
    "LocalEvent",
    "ProtonCalendar",
    "ProtonEvent",
    "SyncMapping",
    "engine",
    "ical",
    "models",
    "srp",
    "cookie_auth",
    "keychain",
]
