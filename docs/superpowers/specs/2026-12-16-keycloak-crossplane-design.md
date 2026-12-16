# Keycloak nach karibik, Realm `hopps` deklarativ per Crossplane

Stand: 2026-12-16, Entwurf zur Freigabe durch Manuel.

## 1. Absicht

Keycloak zieht von captain-kube nach karibik um, der Umzug selbst ist seit dem Test-Rollout vom 2026-11-08
vorbereitet (docs/clusters/gitops-karibik.md, Abschnitt 4c). Neu ist der Wunsch, Realms, Clients, Rollen, Gruppen
und User **deklarativ im Repo** zu pflegen: eine Änderung an einem Client ist ein PR, Flux rollt sie aus, und
Änderungen in der Admin-Konsole werden zurückgesetzt.

Manuel hat sich für **Crossplane mit `provider-keycloak`** entschieden. Der Grund geht über Keycloak hinaus: später
sollen die beg-Preview-Umgebungen als Crossplane-Composition laufen (eine eigene Ressource legt Keycloak-Client,
DB, usw. in einem Rutsch an). Dieses Dokument legt dafür das Fundament, die Previews selbst sind ein eigenes Projekt.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**
- Crossplane (v2.x) und `provider-keycloak` (v3.x) laufen auf karibik, per Flux aus diesem Repo.
- Realm `hopps` mit allen Einstellungen, Rollen, Gruppen, den 6 eigenen Clients, Mappern und Scopes als
  Crossplane-Ressourcen im Repo.
- Keycloak läuft danach produktiv auf karibik, Issuer bleibt `https://auth.kube.hummler.com/realms/hopps`.
- Cutover wie bei Kimai/Vaultwarden: Test zuerst, lokales Backup auf Manuels Mac (`~/Backups/keycloak/…`),
  Umschalten erst nach Manuels OK.

**Nicht-Ziele**
- Keine Änderung an den Keycloak-Instanzen `beg` und `pro-makler`; die beg-Preview-Clients bleiben
  `KeycloakOIDCClient` des Operators, bis das Composition-Projekt sie ablöst.
- Kein DNS per Crossplane: für all-inkl gibt es weder Crossplane- noch Terraform-Provider. DNS bleibt Handarbeit.
- Der Keycloak-Server selbst bleibt beim offiziellen Operator (`Keycloak`-CR), Crossplane verwaltet nur den Inhalt.

**Anti-Ziele (wäre ein Fehlschlag, auch wenn es technisch läuft)**
- Ein Client bekommt beim Übernehmen ein neues Secret oder eine neue ID → dtrack, Grafana, oauth2-proxy,
  Apicurio oder hopps-Apps melden sich nicht mehr an.
- Der Issuer ändert sich → alle Tokens werden abgelehnt.
- Löschen einer CR im Repo löscht den Realm oder echte User samt Passwörtern in Keycloak.
- Bestehende Passwörter der User werden überschrieben.

## 3. Ausgangslage (geprüft 2026-12-16)

- captain-kube: Keycloak 26.3.1 (Bitnami), Pod `keycloak-0` seit 513 Tagen, Image nur noch im Node-Cache.
  Ingress: `auth.kube.hummler.com`, `auth.hopps.cloud`, `auth.hopps.app`. Issuer auf allen drei Hosts:
  `https://auth.kube.hummler.com/realms/hopps` (hostnameStrict).
- karibik: Operator 26.8.2, CR `keycloak` mit DB in CNPG, Test-Dump vom 2026-11-08, Hostname
  `auth.karibik.hummler.com`. Daneben die Instanzen `beg` und `pro-makler` im selben Namespace.
- Realm `hopps`: Clients `dtrack` (public), `grafana`, `hopps` (public), `oauth2-proxy`, dazu
  `apicurio-registry-api` und `apicurio-studio` – Apicurio ist seit Commit 24d0813 entfernt, diese beiden Clients
  werden **nicht** übernommen, sondern nach dem Cutover in der Konsole gelöscht. 6 User: 3 mit Passwort, 4 melden
  sich über den Identity-Provider **GitHub** an (`manuelhummler`, `3thr3n`, `98jan`, `byte-sized-emi`, Stand
  2026-12-16). 2 Gruppen, 3 Realm-Rollen. Realm `master`: nur Admin `hummli`.
- Folge für den GitHub-Login: Doku 4c sah vor, den Identity-Provider nach dem Umzug zu löschen und Keycloak keinen
  Internet-Egress zu geben. Damit wären die vier GitHub-User ausgesperrt. Neu: siehe 5.7.
- Grenzen des Operators: keine User-CRs, `KeycloakRealmImport` nur beim Anlegen, `KeycloakOIDCClient` ohne
  Client-Rollen-Zuweisung und mit festem `fullScopeAllowed: false` (Spike A, 2026-11-25).

## 4. Varianten (entschieden)

| Variante | Für | Gegen |
| --- | --- | --- |
| **Crossplane + provider-keycloak** (gewählt) | Je Objekt eine Ressource, laufender Abgleich mit Drift-Korrektur, Grundlage für spätere Compositions (Previews, weitere Plattform-APIs) | Neue Plattform-Komponente (Crossplane-Core + Provider, ~100 CRD-Typen), Terraform-basierter Provider, Eigenheiten mit Flux (Webhook-Konvertierung der CRDs) |
| keycloak-config-cli als Job | Klein, eine YAML pro Realm, kein Operator | Abgleich nur bei Änderung/Intervall, keine Basis für Compositions |
| Nur Keycloak-Operator | Schon da | Keine User, Client-CR mit Lücken, Realm nur beim Anlegen |

Manuel hat Crossplane gewählt (2026-12-16), weil er die Preview-Umgebungen ebenfalls so umsetzen will.

## 5. Aufbau

### 5.1 Crossplane und Provider (neue Flux-Kustomizations in `clusters/karibik/infrastructure.yaml`)

| Kustomization | Pfad | Inhalt |
| --- | --- | --- |
| `crossplane` | `infrastructure/karibik/crossplane` | Namespace `crossplane-system`, HelmRepository `crossplane-stable` (charts.crossplane.io/stable), HelmRelease Crossplane v2.x, Cilium-Policies |
| `crossplane-providers` | `infrastructure/karibik/crossplane-providers` | `Provider` `provider-keycloak` (v3.x, Paket `xpkg.crossplane.io/crossplane-contrib/provider-keycloak`), `DeploymentRuntimeConfig` mit securityContext/Ressourcen; healthCheck auf `Provider` Healthy |
| `keycloak-config` | `infrastructure/karibik/keycloak-config` | `ProviderConfig`, Zugangs-Secret (SOPS), alle Ressourcen des Realms `hopps` |

Reihenfolge: `crossplane` → `crossplane-providers` → `keycloak-config` (dependsOn zusätzlich `keycloak`).

Festlegungen:
- **Namespaced Ressourcen** (`*.keycloak.m.crossplane.io`, Crossplane v2): alle Realm-Ressourcen liegen im
  Namespace `keycloak-config`, nicht cluster-weit. Passt zu Flux-Namespaces und später zu Compositions je Preview.
- **CRD-Konvertierung:** provider-keycloak v3 nutzt Webhook-Konvertierung; Crossplane injiziert das CA-Bundle in
  `spec.conversion`. Die CRDs gehören dem Crossplane-Paketmanager, nicht Flux – Flux legt nur den `Provider` an, daher
  kein Konflikt. Keine CRDs aus dem Provider ins Repo kopieren.
- **Ressourcen/Pod-Security:** Crossplane-Core und Provider bekommen per Helm-Values bzw. `DeploymentRuntimeConfig`
  `runAsNonRoot`, `seccompProfile: RuntimeDefault`, `drop: ALL`, Requests/Limits (Richtwert Core 100m/256Mi,
  Provider 100m/256Mi–512Mi, im Test messen). gibbs-kube liegt bei 58 % Speicher.
- **Netz:** default-deny in `crossplane-system` plus Freigaben: Egress zum API-Server, Egress zu
  `xpkg.crossplane.io`/`ghcr.io` (Paket-Download, `toFQDNs` 443), Egress Provider → Keycloak-Pods Port 8080
  (Namespace `keycloak`, `app=keycloak`); im Namespace `keycloak` passende Ingress-Freigabe von
  `crossplane-system`. Webhook-Port des Providers für den API-Server freigeben.
- **Renovate:** Crossplane-Chart und Provider-Paket bekommen Versionen mit Renovate-Regel (Provider-Paket per
  Regex-Manager, falls nicht nativ erkannt).

### 5.2 Zugang des Providers zu Keycloak

- Im Realm `master` ein vertraulicher Client `crossplane` mit Service-Account und Realm-Rolle `admin`
  (master-Realm-Admin, nötig für Realm-Einstellungen). Angelegt einmalig von Hand in der Konsole auf
  **captain-kube** vor dem finalen Dump, damit er mitkommt – oder nach dem Cutover auf karibik; siehe 6.
- Secret `keycloak-crossplane` (SOPS, `infrastructure/karibik/keycloak-config/provider-secret-encrypted.yaml`) mit
  JSON-Credentials für den Provider: `client_id`, `client_secret`, `url = http://keycloak-service.keycloak:8080`,
  `realm = master`. Interne URL, nicht der öffentliche Host (kein Umweg über den Load Balancer).
- `ProviderConfig` `keycloak` (namespaced, Namespace `keycloak-config`) verweist darauf.

### 5.3 Realm `hopps` als Ressourcen

Je Objekt eine Datei bzw. eine Datei je Client mit seinen Mappern:

```
infrastructure/karibik/keycloak-config/
  kustomization.yaml
  provider-config.yaml
  provider-secret-encrypted.yaml
  hopps/
    realm.yaml               # Realm (Einstellungen, Login, Token-Lebensdauern, Themes)
    roles.yaml               # 3 Realm-Rollen
    groups.yaml              # 2 Gruppen + Rollen-Zuordnung
    client-scopes.yaml       # eigene Scopes/Mapper, falls vorhanden
    clients/<client-id>.yaml # 6 Clients inkl. Protocol-Mapper, Default-Scopes, Rollen
  master/
    admin-user.yaml          # nur hummli, siehe 5.5
```

Inhalt wird **aus dem echten Realm abgeleitet** (Export über die Admin-API von captain-kube), nicht neu erfunden.
Ziel: nach der Übernahme meldet Crossplane für jede Ressource `Synced=True`, ohne dass Keycloak sich ändert.

### 5.4 Übernahme bestehender Objekte (Import statt Neuanlage)

- Jede Ressource bekommt die Annotation `crossplane.io/external-name` mit der **Keycloak-ID** des bestehenden
  Objekts (Realm: Name `hopps`; Clients: interne UUID, z. B. `grafana` = `a1783fa3-…`; Rollen, Gruppen, User: ihre
  IDs). Die IDs sind nach dem Dump-Restore auf karibik identisch mit captain-kube.
- Erster Lauf mit `managementPolicies: ["Observe"]`: Crossplane liest nur. Abweichungen zwischen Repo und Keycloak
  stehen dann im Status (`status.atProvider`) und werden im Repo korrigiert, bis nichts mehr abweicht.
- Danach Umstellung auf volle Verwaltung (`["*"]`) per PR.
- **Client-Secrets:** Das bestehende Secret wird **nicht** ins Repo geschrieben und nicht neu erzeugt. Der Provider
  liest es und legt es per `writeConnectionSecretToRef` als Kubernetes-Secret ab (nützlich für Apps auf karibik).
  Ob provider-keycloak v3 das Secret ohne `clientSecretSecretRef` unangetastet lässt, wird im Test (Schritt 3)
  geprüft – das ist die wichtigste Prüfung. **Rückfallebene**, falls der Provider ein Secret setzen will: die
  bestehenden Secrets (aus der Admin-API gelesen) per SOPS ins Repo und über `clientSecretSecretRef` mit genau dem
  bisherigen Wert setzen. Für die Apps ändert sich dadurch nichts. (Entscheidung des Bauenden, 2026-12-16.)
- **Schutz vor Löschen:** Realm und User mit `deletionPolicy: Orphan`, `managementPolicies` ohne `Delete`. Ein
  Entfernen aus dem Repo löst dann nur die Verwaltung, löscht aber nichts in Keycloak. Clients, Rollen, Gruppen,
  Mapper: normales `Delete`, das ist gewollt (Aufräumen per PR).

### 5.5 User (entschieden 2026-12-16)

Manuel: vorerst wird **nur sein Admin-User** deklarativ verwaltet, das ist `hummli` im Realm `master`. Alle anderen
User (im Realm `hopps`) bleiben unverwaltet und werden weiter in der Konsole gepflegt. Crossplane fasst User ohne
Ressource im Repo nicht an.

- `hummli` wird per `external-name` (User-ID) übernommen, nicht neu angelegt. Kein Passwortfeld: das bestehende
  Passwort bleibt, Crossplane verwaltet es nicht.
- `deletionPolicy: Orphan`, `managementPolicies` ohne `Delete`: Entfernen aus dem Repo löscht den Admin nie.
- Verwaltet werden Stammdaten (E-Mail, Name, `enabled`) und die Rolle `admin` im Realm `master`.
- Datei: `infrastructure/karibik/keycloak-config/master/admin-user.yaml`.

### 5.6 Realm `master`

Der Realm `master` selbst (Einstellungen) wird nicht verwaltet, nur der Admin-User `hummli` (5.5). Der Client
`crossplane` (5.2) bleibt außerhalb von Crossplane (Henne-Ei: Crossplane braucht ihn, um zu arbeiten).

### 5.7 Identity-Provider GitHub

Bleibt erhalten und wird als Ressource im Repo verwaltet (Client-ID/Secret der GitHub-OAuth-App per SOPS, Werte aus
dem bestehenden IdP übernommen). Keycloak bekommt eine Egress-Freigabe nach `github.com` und `api.github.com`
(Port 443, `toFQDNs`) in `infrastructure/karibik/keycloak/networkPolicy.yaml`. Die Callback-URL der GitHub-OAuth-App
enthält `auth.kube.hummler.com` und bleibt damit gültig, weil der Issuer-Host gleich bleibt.
(Vorschlag, Bestätigung durch Manuel offen.)

## 6. Ablauf

1. **PR 1 – Crossplane-Fundament:** `crossplane`, `crossplane-providers`, Netz-Policies, Renovate. Prüfen: Provider
   `Healthy`, CRDs `*.keycloak.m.crossplane.io` vorhanden, Speicherbedarf gemessen.
2. **Test-Instanz auffrischen:** frischer Dump von captain-kube, Restore in die Test-DB auf karibik (Ablauf
   Doku 4c Schritt B.3–B.5, nur ohne DNS). captain-kube bleibt produktiv.
3. **PR 2 – Realm `hopps` im Observe-Modus** gegen die Test-Instanz (Hostname dort noch
   `auth.karibik.hummler.com`): Client `crossplane` im master-Realm auf karibik von Hand anlegen, Secret in SOPS,
   Ressourcen mit `external-name`, `Observe`. Abweichungen beseitigen, dann `["*"]`; prüfen, dass kein Client-Secret
   und keine ID sich geändert hat (Vergleich Admin-API vorher/nachher) und ein Login bei einem Client klappt.
4. **Cutover (nach Manuels OK):**
   1. Lokales Backup auf Manuels Mac: `pg_dump` von captain-kube nach `~/Backups/keycloak/2026-12-xx/keycloak.dump`
      plus Realm-Export (JSON) als zweite Sicherung.
   2. Client `crossplane` im master-Realm auf **captain-kube** anlegen (gleiche Client-ID und gleiches Secret wie
      im Test), damit er mit dem finalen Dump kommt.
   3. Alle Crossplane-Ressourcen in `keycloak-config` mit der Annotation `crossplane.io/paused: "true"` anhalten
      (das Suspenden der Flux-Kustomization allein stoppt Crossplane nicht) und die Kustomization suspenden, damit
      Flux die Annotation nicht wieder entfernt.
   4. Doku 4c Schritt B.1–B.5 (captain-kube auf 0, finaler Dump, Schema-Reset und Restore auf karibik).
   5. **Hostname** in `infrastructure/karibik/keycloak/keycloak.yaml` auf `https://auth.kube.hummler.com`
      und Ingress um `auth.kube.hummler.com`, `auth.hopps.cloud`, `auth.hopps.app` ergänzen (PR, vorbereitet).
   6. DNS der drei Hosts bei all-inkl auf 2.31.111.21 (Manuel oder per Hand nach OK), Zertifikate abwarten.
   7. Prüfen: Issuer auf allen drei Hosts `https://auth.kube.hummler.com/realms/hopps`, Login dtrack, Grafana,
      oauth2-proxy, eine hopps-App.
   8. `keycloak-config` wieder aufnehmen und die Pause-Annotation entfernen; alle Ressourcen `Synced=True`,
      keine Änderung in Keycloak. Login per GitHub einmal testen.
   Rollback bis 4.6: DNS zurück, StatefulSet auf captain-kube wieder auf 1.
5. **Aufräumen (eigener PR, nach einigen Tagen):** Keycloak auf captain-kube entfernen, `base/apps/keycloak`
   (Bitnami) löschen, Doku 4c aktualisieren, Clients `apicurio-registry-api`/`apicurio-studio` in der Konsole
   löschen.

## 7. Was beim Bauen zu entscheiden bleibt

- Genaue Versionen (Crossplane 2.x, provider-keycloak 3.x) zum Zeitpunkt des PRs, inkl. Prüfung, ob v3 die
  namespaced Ressourcen mit Crossplane v2 voll unterstützt; falls nicht, cluster-weite Ressourcen nehmen.
- Feldweise Übersetzung des Realm-Exports in die Ressourcen; welche Realm-Attribute explizit gesetzt werden
  (alles, was vom Keycloak-Default abweicht).
- Ob der Provider-Zugang `admin` im master-Realm braucht oder ein engeres Rollenset reicht.
- Labels/Struktur der Cilium-Policies nach Repo-Konvention.

## 8. Offene Fragen an Manuel

1. GitHub-Login behalten und Keycloak dafür Egress nach GitHub geben (5.7)?
User-Frage am 2026-12-16 beantwortet (5.5).
