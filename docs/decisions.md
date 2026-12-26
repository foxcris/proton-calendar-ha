# Architektur-Entscheidungen (ADR)

Format: DEC-###, Status, Kontext, Entscheidung, Konsequenzen, Quellen.

## DEC-001: Konformität mit HA-Add-on- und Marketplace-Vorgaben

**Status:** angenommen

**Kontext:** Das Projekt vertreibt ein HA-Add-on (`repository.yaml`,
`addon/`) und eine Custom-Integration (`custom_components/`, HACS).
Beide Distributionswege haben offizielle Struktur- und Meta-Vorgaben.

**Entscheidung:** Das Projekt hält sich an die offiziellen Vorgaben
für HA-Add-ons (developers.home-assistant.io) und HACS/Marketplace
(hacs.xyz, contributors.home-assistant.io). Die daraus abgeleiteten,
projektverbindlichen Anforderungen sind als REQ-017/REQ-018 im
Anforderungskatalog erfasst — die externen Dokumente selbst werden
nicht kopiert, sondern verlinkt (Drift-Schutz).

**Konsequenzen:** Struktur- und Meta-Änderungen (repository.yaml,
config.yaml, hacs.json, manifest.json) sind an den REQs zu prüfen;
Upstream-Änderungen der Guidelines erfordern Nachziehen der REQs.

**Quellen:**
- https://developers.home-assistant.io/docs/add-ons/repository
- https://developers.home-assistant.io/docs/add-ons (Entwicklung)
- https://www.hacs.xyz/docs/publish/integration/
- https://contributors.home-assistant.io/marketplace/reference/repository-structure/
