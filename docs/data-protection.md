# Datenschutz & Verschlüsselung

## Grundhaltung

Der Nutzer bleibt „Herr der eigenen Daten": Kalenderdaten werden ausschließlich lokal im Add-on verarbeitet. Es gibt keine Third-Party-Endpunkte und keine Telemetrie.

## Datenminimierung

| Daten | Behandlung |
| --- | --- |
| Proton-Credentials | Nur für den Login, transient |
| Session-Cookies | Transient |
| Kalender-/Event-Daten | SQLite unter `/data`, ausschließlich lokal |
| `API_TOKEN` | Bearer-Auth, Environment/Options |

## Verschlüsselung

- **E2E OpenPGP gegenüber Proton:** Events werden verschlüsselt gespeichert; die Entschlüsselung erfolgt nur im Prozess, um lokal ausgeliefert zu werden.
- **TLS zur Proton-API:** Der Transport zur Proton-API läuft über TLS.
- **REST-API nur lokal:** Trotz `host_network` verlangen alle Endpoints einen Bearer-Token; die HA-Integration nutzt als Standard `127.0.0.1`.

## Secrets-Handhabung

- Secrets erscheinen nie in Logs oder Exception-Messages; im Fehlerfall werden nur HTTP-Status und API-Code gemeldet.
- Die Passphrase wird per `--passphrase-fd` über eine Temp-Datei übergeben, niemals über `argv`.
- Secrets gelangen ausschließlich über `options.json` bzw. Umgebungsvariablen in das System.
- **Leak-Protokoll:** Leak sofort melden, rotieren, dokumentieren.
