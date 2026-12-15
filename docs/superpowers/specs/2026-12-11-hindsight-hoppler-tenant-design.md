# Hindsight: eigener Zugang und eigenes Schema für Hoppler (Entwurf 2026-12-11)

## Worum es geht

Hoppler bekommt in der bestehenden Hindsight-Instanz auf karibik einen eigenen API-Key. Hinter dem Key
liegt ein eigenes Postgres-Schema, sodass Hoppler nur die eigenen Banks sieht und nie die von Hermes.
Hoppler greift aus dem Internet zu und bekommt eine eigene UI. Für Hermes ändert sich nach außen nichts.

## Ziele

- Hopplers Key erreicht nur Hopplers Schema, über API, MCP und UI.
- Die Daten-API ist aus dem Internet erreichbar, aber nur mit Hopplers Key. Der Hermes-Key funktioniert
  weiterhin nur im Cluster, auch wenn er einmal durchsickert.
- Das bestehende Hermes-Gedächtnis (Bank `hermes`, 389 Fakten) bleibt vollständig erhalten.

## Nicht-Ziele

- Einschränkung auf eine einzelne Bank: Innerhalb des eigenen Schemas darf Hoppler weitere Banks anlegen.
- Eigener LLM-Zugang für Hoppler: retain und reflect laufen über das vorhandene ChatGPT-Abo (entschieden),
  das 5-Stunden-Limit wird geteilt.
- SSO für die UIs, Rate-Limits, Schutz der Daten vor dem Cluster-Admin.

## Was auf keinen Fall passieren darf

- Hermes steht nach dem Umstellen mit leerem Gedächtnis da und schreibt in eine neue, leere Bank.
- Ein Konfigurationsfehler macht den Hermes-Key von außen nutzbar.

## Ausgangslage

- `ApiKeyTenantExtension`: ein gemeinsamer Bearer-Key, alles im Schema `public`.
- In `public` liegen die Banks `hermes` (389 Fakten) und `hoppler` (leer).
- Die Daten-API (Port 8888) ist nur aus dem Cluster erreichbar (Hermes-Pod, Control Plane); der Ingress
  führt nur zur Control Plane.
- Die Control Plane kennt keine Benutzer und keinen Bank-Filter; sie zeigt, was ihr einer Key sieht.

## Betrachtete Wege

**Trennung der Daten** (entschieden: eigenes Schema)

| Weg | Abwägung |
| --- | --- |
| Eigenes Schema in der bestehenden Instanz (`StaticKeysTenantExtension`) | ein Pod, eine DB, Trennung auf Datenbank-Ebene; die Extension muss in den Pod, das bestehende Gedächtnis muss einmal umziehen |
| Zweite Hindsight-Instanz | vollständige Trennung und eigener LLM-Zugang möglich; rund 2 GB RAM und ein zweites Release |
| Nur eigene Bank, gleicher Key | keine Zugriffsgrenze, verworfen |

**Daten-API im Internet nur für Hoppler** (entschieden: Traefik-Filter)

| Weg | Abwägung |
| --- | --- |
| Traefik-Route lässt nur Anfragen mit Hopplers Key im `Authorization`-Header durch | kein eigener Code, ein Fehler führt zu „nichts kommt durch“; der Key steht im Routen-Objekt im Cluster (nicht in Git), Vergleich nicht in konstanter Zeit |
| Zweiter API-Pod, der nur Hopplers Key kennt | strengste Trennung; 2 GB RAM, zwei Pods migrieren dieselbe DB |
| Marker-Header von Traefik plus eigene Unterklasse der Extension | richtige Ebene, aber eigener Code und offen, wenn der Marker fehlt |

## Entwurf

### Extension im API-Pod

Die `StaticKeysTenantExtension` besteht aus zwei Python-Dateien ohne Abhängigkeiten. Sie werden aus dem
Hindsight-Repository beim Tag `v1.2.1` (passend zur Chart-Version) ins Repo übernommen, als ConfigMap
nach `/app/extensions` in den API-Pod gehängt und über `PYTHONPATH` gefunden. Kein eigenes Image.
Die ConfigMap ist von der Flux-Variablenersetzung ausgenommen (der Quelltext enthält `$` in Regex-Mustern).

Bei einem Chart-Update wird der Stand der beiden Dateien mit dem neuen Tag verglichen (Betriebshinweis in 4g).

### Benutzer und Schlüssel

| Benutzer | Schema | Key | Wer ihn benutzt |
| --- | --- | --- | --- |
| `manuel` | `user_manuel` | der bestehende Key, unverändert | Hermes-Plugin, bestehende Control Plane |
| `hoppler` | `user_hoppler` | neu, 64 Hex-Zeichen | Hoppler von außen, Hopplers Control Plane |

SOPS-Dateien im Overlay `infrastructure/karibik/hindsight/`:

- `hindsight-api-key-encrypted.env` bleibt unverändert. Das Hermes-Overlay bindet diese Datei ein, deshalb
  darf Hopplers Key dort nicht hinein.
- neu `hindsight-tenants-encrypted.yaml`: Secret-Manifest mit einem Values-Block, darin `HINDSIGHT_API_TENANT_USERS: "manuel:<Key>,hoppler:<Key>"` für den API-Pod. (Bei der Umsetzung geändert: als `.env` mit `targetPath` hätte Flux die Liste am Komma getrennt.)
- neu `hindsight-hoppler-encrypted.env`: Hopplers Daten-API-Key und ein eigener UI-Access-Key für Hopplers
  Control Plane.
- `configs/secret-encrypted.env`: `HINDSIGHT_HOPPLER_DOMAIN` und `HINDSIGHT_HOPPLER_API_KEY` (für die
  Traefik-Regel).

Hopplers Key steht damit an drei Stellen, der Key von Manuel an zwei. Das Rotieren wird in 4g beschrieben.

### Zugang für Hoppler

Ein eigener Host, Vorschlag `hindsight-hoppler.hummler.com` (DNS `*.hummler.com` zeigt schon auf karibik):

- `/` führt zu einer zweiten Control Plane, die mit Hopplers Key arbeitet und einen eigenen Access-Key hat.
  Sie wird über `extraObjects` des Charts erzeugt, damit ihr Image an der Chart-Version hängt.
- `/v1` und `/mcp` führen über eine Traefik-`IngressRoute` zur Daten-API, aber nur, wenn der Header exakt
  `Authorization: Bearer <Hopplers Key>` lautet. Alles andere erreicht die API nicht. (Nach dem Review ergänzt:
  eine Middleware setzt den Header fest auf Hopplers Key, weil Traefik bei mehreren `Authorization`-Headern nur
  prüft, ob einer passt.)
- Cilium: Traefik darf zusätzlich an Port 8888 der API. (Nach dem Review ergänzt: Das gilt für jede Traefik-Route,
  nicht nur für Hopplers; das Restrisiko steht in Abschnitt 4g der Cluster-Doku.) Die bestehenden Regeln für die Control Plane greifen
  über das Komponenten-Label auch für die zweite.

Der bestehende Host `hindsight.hummler.com` bleibt reine UI für Manuel.

### Umzug des bestehenden Gedächtnisses

Die Extension legt auch Manuel in ein eigenes Schema (`user_manuel`); `public` ist danach über keinen Key
mehr erreichbar. Ablauf, von Hand und in dieser Reihenfolge:

1. Hermes anhalten (nur Deployment auf 0; die Flux-Kustomization bleibt aktiv, weil `hindsight` per
   `dependsOn` an ihr hängt), damit nichts in eine neue leere Bank schreibt.
2. Bank `hermes` aus `public` exportieren (`hindsight-admin export-bank`), Archiv auf das Cache-Volume.
3. Änderung ausrollen; der API-Pod startet mit der neuen Extension.
4. Schemas anlegen (`hindsight-admin run-db-migration`), Bank nach `user_manuel` importieren
   (`import-bank --schema user_manuel`). Die Embeddings werden lokal neu berechnet, ein LLM ist nicht nötig.
5. Faktenzahl vergleichen, Hermes wieder starten, Recall im Chat prüfen.

`public` bleibt unangetastet als Rückfall: Ein Revert des Commits stellt den alten Zustand wieder her.
Die alten Daten in `public` werden erst später gelöscht. Die leere Bank `hoppler` in `public` zieht nicht um.

### Prüfung nach dem Rollout

- Von außen: mit Hopplers Key `200`, mit dem Hermes-Key und ohne Key keine Antwort der API.
- Hopplers UI zeigt keine Bank `hermes`; die bestehende UI zeigt `hermes` mit 389 Fakten.
- Hermes findet eine alte Erinnerung wieder.

## Offene Punkte für die Umsetzung

- Ob das Anlegen eines Tenant-Schemas als Rolle `hindsight` durchläuft (die Extension `vector` liegt in
  `public` und wurde als Superuser angelegt). Wird in Schritt 4 als Erstes geprüft, vor dem Import.
- Doku: Abschnitt 4g in `docs/clusters/gitops-karibik.md` wird ergänzt (Entscheidungen, Aufbau, Betrieb,
  Stolpersteine).

## Meine Festlegungen (bitte prüfen)

- Benutzernamen `manuel` und `hoppler`, Host `hindsight-hoppler.hummler.com`.
- Hoppler-spezifische Teile liegen im karibik-Overlay, Extension und Umstellung des Tenant-Modus in der Base.
- `/mcp` wird neben `/v1` freigegeben.
- Den Umzug führe ich nur nach ausdrücklicher Freigabe aus; er hält Hermes für einige Minuten an.
