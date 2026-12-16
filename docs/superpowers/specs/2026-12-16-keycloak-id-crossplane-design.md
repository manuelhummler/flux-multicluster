# Neues Keycloak `id.hummler.com` auf karibik, Inhalt deklarativ per Crossplane

Stand: 2026-12-16, Entwurf zur Freigabe durch Manuel. Ersetzt das verworfene Migrationsdesign
(`2026-12-16-keycloak-crossplane-design.md`, Neuaufbau statt Migration).

## 1. Absicht

Auf karibik entsteht ein **neues** Keycloak unter `id.hummler.com`. Realms, Clients, Rollen, Gruppen und
ausgewählte User werden **deklarativ im Repo** gepflegt: eine Änderung ist ein PR, Flux rollt sie aus, Crossplane
gleicht Keycloak laufend ab und setzt Änderungen aus der Admin-Konsole zurück.

Manuel hat am 2026-12-16 entschieden:
- **Keine Migration** der Realms und User aus dem alten Keycloak `auth.kube.hummler.com` (captain-kube).
  Neu aufsetzen, erster Realm heißt `hummler`.
- **Crossplane mit `provider-keycloak`**, auch als Grundlage dafür, später die beg-Preview-Umgebungen per
  Crossplane-Composition umzusetzen (eigenes Projekt).
- **Deklarative User:** vorerst nur sein Admin-User. Alle anderen User werden in der Konsole gepflegt; Crossplane
  fasst User ohne Ressource im Repo nicht an.
- **GitHub-Login** kommt später Schritt für Schritt per Crossplane dazu, nicht in diesem Schritt.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**
- Crossplane (v2.x) und `provider-keycloak` (v3.x) laufen auf karibik, per Flux aus diesem Repo.
- Keycloak-Instanz für `id.hummler.com` über den vorhandenen Keycloak Operator, eigene leere Datenbank in CNPG.
- Realm `hummler` und Manuels Admin-User als Crossplane-Ressourcen im Repo.

**Nicht-Ziele**
- Kein Umzug von Realm `hopps`, seinen Clients und Usern.
- Keine Änderung an Apps, die heute am alten Keycloak hängen (dtrack, oauth2-proxy, Grafana auf captain-kube). Sie laufen weiter gegen `auth.kube.hummler.com`; ihr Umzug auf `id.hummler.com` ist je App ein
  eigener Schritt (siehe 7).
- Keine Änderung an den Instanzen `beg` und `pro-makler`; die beg-Preview-Clients bleiben `KeycloakOIDCClient`.
- Kein GitHub-Identity-Provider, kein SMTP, kein Internet-Egress für Keycloak.
- Kein DNS per Crossplane (für all-inkl gibt es keinen Provider). Nötig ist auch keiner: `*.hummler.com` zeigt
  per Wildcard bereits auf karibik (2.31.111.21, geprüft 2026-12-16).

**Anti-Ziele**
- Das alte Keycloak auf captain-kube wird berührt oder abgeschaltet, solange noch Apps daran hängen.
- Entfernen einer Ressource aus dem Repo löscht den Realm `hummler` oder den Admin-User.
- Das Admin-Passwort steht im Klartext im Repo oder wird bei jedem Abgleich zurückgesetzt.

## 3. Ausgangslage (geprüft 2026-12-16)

- captain-kube: Keycloak 26.3.1 (Bitnami), produktiv für `auth.kube.hummler.com`, `auth.hopps.cloud`,
  `auth.hopps.app`, Issuer `https://auth.kube.hummler.com/realms/hopps`. Image nur noch im Node-Cache.
  Abhängig: dtrack, oauth2-proxy, Grafana (alle captain-kube). Die hopps-Umgebungen haben ein eigenes Keycloak
  auf dem hopps-Cluster (Issuer `https://id.hopps.cloud/realms/hopps`, `https://id.dev.hopps.cloud/realms/hopps`);
  der Client `hopps` im zentralen Realm ist vermutlich ein Überbleibsel.
- karibik: Keycloak Operator 26.8.2 im Namespace `keycloak` mit drei Instanzen: `keycloak` (Test-Kopie des alten
  Keycloak vom 2026-11-08 unter `auth.karibik.hummler.com`, DB `keycloak`), `beg`, `pro-makler`. Die
  Cilium-Policies in `infrastructure/karibik/keycloak/networkPolicy.yaml` gelten für alle Instanzen im Namespace.
- Muster für neue Instanzen: `infrastructure/karibik/keycloak-beg/` (eigene CNPG-Rolle/DB,
  `bootstrapAdmin.service` mit SOPS-Secret, eigener Traefik-Ingress).

## 4. Varianten

**Wie der Inhalt gepflegt wird (entschieden: Crossplane)**

| Variante | Für | Gegen |
| --- | --- | --- |
| **Crossplane + provider-keycloak** (gewählt) | Je Objekt eine Ressource, laufender Abgleich, Basis für Compositions (Previews) | Neue Plattform-Komponente (Core + Provider, ~100 CRD-Typen), Terraform-basierter Provider |
| keycloak-config-cli als Job | Klein, eine YAML pro Realm | Abgleich nur bei Änderung, keine Compositions |
| Nur Keycloak-Operator | Schon da | Keine User, Client-CR mit Lücken, Realm nur beim Anlegen |

**Wo die neue Instanz läuft (Entscheidung des Bauenden)**
- Gewählt: **neue `Keycloak`-CR `id` mit eigener DB `keycloak-id`**, nach dem Muster von `keycloak-beg`. Die
  Test-Instanz `keycloak` (Kopie des alten Keycloak) wird im selben Zug entfernt, ihre DB per CNPG
  `ensure: absent` gelöscht. Alles per Repo, kein Handgriff mit `psql` am Cluster.
- Verworfen: die bestehende CR `keycloak` umbauen und ihre DB von Hand leeren – manuell, nicht rückgängig zu
  machen, ohne Vorteil.

## 5. Aufbau

### 5.1 Crossplane und Provider (neue Flux-Kustomizations in `clusters/karibik/infrastructure.yaml`)

| Kustomization | Pfad | Inhalt |
| --- | --- | --- |
| `crossplane` | `infrastructure/karibik/crossplane` | Namespace `crossplane-system`, HelmRepository `crossplane-stable` (charts.crossplane.io/stable), HelmRelease Crossplane v2.x, Cilium-Policies |
| `crossplane-providers` | `infrastructure/karibik/crossplane-providers` | `Provider` `provider-keycloak` (v3.x, `xpkg.crossplane.io/crossplane-contrib/provider-keycloak`), `DeploymentRuntimeConfig`; healthCheck auf `Provider` Healthy |
| `keycloak-id` | `infrastructure/karibik/keycloak-id` | `Keycloak`-CR `id`, Ingress, DB-Secret, Bootstrap-Secret (5.2) |
| `keycloak-id-config` | `infrastructure/karibik/keycloak-id-config` | `ProviderConfig`, Provider-Zugang, Realm `hummler`, Admin-User (5.3) |

Reihenfolge: `crossplane` → `crossplane-providers`; `keycloak-operator` + `cloudnative-pg-cluster` + `keycloak`
(Namespace-Policies) → `keycloak-id`; beide Stränge → `keycloak-id-config`.

Festlegungen:
- **Namespaced Ressourcen** (`*.keycloak.m.crossplane.io`, Crossplane v2) im Namespace `keycloak-id-config`.
- **CRDs gehören dem Crossplane-Paketmanager**, Flux legt nur den `Provider` an. provider-keycloak v3 nutzt
  Webhook-Konvertierung mit CA-Bundle in `spec.conversion` – deshalb keine Provider-CRDs ins Repo kopieren.
- **Pod-Security/Ressourcen:** Crossplane-Core und Provider mit `runAsNonRoot`, `seccompProfile: RuntimeDefault`,
  `drop: ALL`; Requests/Limits (Richtwert je 100m/256Mi, Provider bis 512Mi, im Rollout messen). gibbs-kube liegt
  bei 58 % Speicher.
- **Netz:** default-deny in `crossplane-system` plus Freigaben: API-Server, Paket-Registry (`xpkg.crossplane.io`,
  `ghcr.io`, 443), Provider → Keycloak-Pods `app=keycloak` Port 8080 im Namespace `keycloak` (dort die passende
  Ingress-Freigabe), Webhook-Port des Providers vom API-Server.
- **Renovate:** Crossplane-Chart und Provider-Paket mit Versionen, die Renovate erkennt (Provider-Paket notfalls
  per Regex-Manager).

### 5.2 Keycloak-Instanz `id`

- `Keycloak`-CR `id` im Namespace `keycloak`, Einstellungen wie die bisherige CR `keycloak` (HTTP intern,
  `proxy.headers: xforwarded`, Metriken, `unsupported.podTemplate` für Pod-Security, 768Mi/1Gi, 1 Instanz).
- `hostname: https://id.hummler.com` (strict). Issuer des neuen Realms: `https://id.hummler.com/realms/hummler`.
- Traefik-Ingress `id.hummler.com` mit cert-manager (`letsencrypt-prod`) und `allow-acme`.
- DB: neue CNPG-Rolle und `Database` `keycloak-id` in `infrastructure/karibik/cloudnative-pg-cluster/`
  (Passwort per SOPS in `secrets/keycloak-id-encrypted.env`), im Overlay als Secret `keycloak-id-db` eingebunden.
- `bootstrapAdmin.service` mit Secret `id-admin` (SOPS): Service-Account-Client im Realm `master` mit
  Admin-Rechten. Er ist der Zugang für den Operator **und** für Crossplane; einen Bootstrap-Admin-User gibt es
  damit nicht.
- Test-Instanz `keycloak` entfernen: CR, Ingress `auth.karibik.hummler.com`, DB-Secret; DB `keycloak` auf
  `ensure: absent`, Rolle danach entfernen. `networkPolicy.yaml` bleibt (Namespace-weit, auch für `beg`), ebenso
  die Flux-Kustomization `keycloak` als Träger dieser Policies (`keycloak-beg` hängt davon ab).

### 5.3 Inhalt per Crossplane

```
infrastructure/karibik/keycloak-id-config/
  kustomization.yaml
  provider-config.yaml               # ProviderConfig "keycloak-id"
  provider-secret-encrypted.yaml     # Credentials-JSON aus id-admin: client_id/secret, url, realm=master
  realm-hummler.yaml                 # Realm "hummler"
  admin-user.yaml                    # Manuels Admin-User + Rollenzuweisung
  admin-user-password-encrypted.yaml # Initialpasswort
```

- Provider-Zugang über die interne URL `http://id-service.keycloak:8080`, Realm `master`, Client aus `id-admin`.
- **Realm `hummler`:** `enabled`, Anzeigename, Login per E-Mail erlaubt, Registrierung aus, Passwort-Reset aus
  (kein SMTP), `sslRequired: external`, Brute-Force-Schutz an, sonst Keycloak-Defaults. `deletionPolicy: Orphan`.
- **Admin-User:** im Realm `master` mit Realm-Rolle `admin` (Admin über alle Realms, Konsole unter
  `https://id.hummler.com/admin/`). Benutzername `hummli` wie bisher, E-Mail aus SOPS. Passwort als
  **Initialpasswort** aus einem SOPS-Secret, `temporary: true`: der Provider setzt es nur beim Anlegen, beim ersten
  Login wird es geändert und danach nicht mehr angefasst. `deletionPolicy: Orphan`.

### 5.4 Später (nicht in diesem Schritt)

- GitHub als Identity-Provider im Realm `hummler` (braucht Egress nach github.com und eine neue GitHub-OAuth-App).
- Clients für die Apps, sobald sie umziehen (siehe 7).
- Compositions für die beg-Previews.

## 6. Ablauf

1. **PR 1 – Crossplane-Fundament:** `crossplane`, `crossplane-providers`, Netz-Policies, Renovate. Prüfen:
   Provider `Healthy`, CRDs `*.keycloak.m.crossplane.io` vorhanden, Speicherbedarf gemessen.
2. **PR 2 – Instanz `id`:** CNPG-Rolle/DB, CR, Ingress, Bootstrap-Secret; Test-Instanz `keycloak` entfernen.
   Prüfen: CR `Ready`, Zertifikat ausgestellt, `https://id.hummler.com/realms/master/.well-known/openid-configuration`
   liefert Issuer `https://id.hummler.com/realms/master`.
3. **PR 3 – Inhalt:** ProviderConfig, Realm `hummler`, Admin-User. Prüfen: Ressourcen `Synced=True`/`Ready=True`,
   Manuel meldet sich unter `https://id.hummler.com/admin/` an und ändert das Initialpasswort; eine Änderung am
   Realm in der Konsole (z. B. Anzeigename) setzt der Provider zurück.

Kein Cutover und kein Backup in diesem Schritt: es wird nichts übernommen, das alte Keycloak bleibt unverändert.
Rollback: PRs zurücknehmen.

## 7. Folgen für bestehende Abhängigkeiten

- **dtrack, oauth2-proxy, Grafana (captain-kube)** bleiben am alten Keycloak
  `auth.kube.hummler.com`, Realm `hopps`. Durch diesen Schritt bricht nichts.
- Umzug je App später: Client im Realm `hummler` per Crossplane anlegen, Issuer der App auf
  `https://id.hummler.com/realms/hummler` umstellen; die Nutzer bekommen neue Konten (keine Übernahme).
- **Altes Keycloak auf captain-kube** bleibt, bis keine App mehr daran hängt. Vor dem Abschalten: lokales Backup
  auf Manuels Mac (`~/Backups/keycloak/<datum>/`, `pg_dump` + Realm-Export), Abschalten nach Manuels OK.
  Risiko bis dahin: das Image existiert nur noch im Node-Cache; ein Neustart auf einem anderen Node scheitert.

## 8. Was beim Bauen zu entscheiden bleibt

- Genaue Versionen (Crossplane 2.x, provider-keycloak 3.x) zum Zeitpunkt des PRs, inkl. Prüfung, ob namespaced
  Ressourcen mit Crossplane v2 voll funktionieren; falls nicht, cluster-weite Ressourcen.
- Ob der Provider ein engeres Rollenset als `admin` im Realm `master` braucht.
- Labels/Struktur der Cilium-Policies nach Repo-Konvention; Doku-Abschnitt in `docs/clusters/gitops-karibik.md`.

## 9. Annahme zur Prüfung durch Manuel

Der Admin-User heißt `hummli` und liegt im Realm `master` (Admin über alle Realms), nicht im Realm `hummler`.
