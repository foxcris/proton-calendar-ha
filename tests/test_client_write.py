"""Client write-path tests: upsert (create) and delete_event.

gpg-independent: GpgKeyring and split_key_and_data_packets are faked,
the HTTP layer is stubbed — the tests verify request building and
response handling, not the crypto itself (covered by test_crypto).
"""

from proton_calendar_sync import client as client_mod
from proton_calendar_sync.client import ProtonCalendarClient
from proton_calendar_sync.models import ProtonEvent


class FakeKeyring:
    """Stands in for crypto.GpgKeyring (no gpg binary needed)."""

    def __init__(self, key, passphrase):
        self.key = key
        self.passphrase = passphrase

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def fingerprints(self):
        return ['FPR0']

    def encrypt_to_packets(self, data, fpr):
        return b'PACKET-' + data[:8]

    def sign_detached(self, data):
        return 'SIG'

    def recover_session_key(self, key_packet, data_packet):
        return ('aes256', b'0123456789abcdef')

    def encrypt_with_session_key(self, data, fpr, algo, key):
        return b'PACKET-' + data[:8]


def _fake_split(msg):
    return (b'KP', b'DP')


def _make_client(monkeypatch, request_stub):
    monkeypatch.setattr(client_mod.crypto, 'GpgKeyring', FakeKeyring)
    monkeypatch.setattr(client_mod.crypto, 'split_key_and_data_packets', _fake_split)
    cli = ProtonCalendarClient(access_token='tok', uid='uid-1')
    monkeypatch.setattr(cli, '_request', request_stub)
    cli._address_signing_key_armored = 'ARMORED-KEY'
    cli._address_passphrase = 'address-pass'
    return cli


# REQ-008
def test_upsert_event_create_sends_key_packets_and_import(monkeypatch):
    """REQ-008: create path builds sync body with KeyPackets, IsImport=0."""
    calls = []

    def request_stub(method, path, body=None, allow_retry=True):
        calls.append((method, path, body))
        return {
            'Responses': [
                {'Response': {'Code': 1000, 'Event': {'ID': 'srv-1'}}}
            ]
        }

    cli = _make_client(monkeypatch, request_stub)
    monkeypatch.setattr(
        cli, 'ensure_calendar_key',
        lambda cid: {'private_key': 'PK', 'passphrase': 'cal-pass', 'member_id': 'member-1'},
    )
    monkeypatch.setattr(
        cli, '_event_from_json',
        lambda resp_event, calendar_id: ProtonEvent(
            uid='u1', calendar_id=calendar_id, summary='s',
            start_ms=0, end_ms=1, modified_ms=2, server_id=resp_event['ID'],
        ),
    )

    event = ProtonEvent(
        uid='u1', calendar_id='cal1', summary='Test',
        start_ms=0, end_ms=1, modified_ms=2,
    )
    result = cli.upsert_event('cal1', event)

    assert result.server_id == 'srv-1'
    method, path, body = calls[0]
    assert (method, path) == ('PUT', 'calendar/v1/cal1/events/sync')
    entry = body['Events'][0]
    assert body['MemberID'] == 'member-1'
    assert body['IsImport'] == 0
    assert 'SharedKeyPacket' in entry['Event'] and 'CalendarKeyPacket' in entry['Event']
    assert 'ID' not in entry  # create carries no server event ID
    assert entry['Overwrite'] == 0


# REQ-009
def test_delete_event_puts_sync_body_with_id_and_member(monkeypatch):
    """REQ-009: delete sends Events:[{ID}] with MemberID when key known."""

    def request_stub(method, path, body=None, allow_retry=True):
        assert (method, path) == ('PUT', 'calendar/v1/cal1/events/sync')
        assert body == {'Events': [{'ID': 'evt-9'}], 'MemberID': 'member-1'}
        return {}

    cli = _make_client(monkeypatch, request_stub)
    cli._id_by_uid['u1'] = 'evt-9'
    cli._cal_keys['cal1'] = {'member_id': 'member-1'}

    cli.delete_event('cal1', 'u1')
