# GitOps-Setup & App-Migration (Karibik)

Schließt direkt an [node-setup-hetzner.md](node-setup-hetzner.md) §14 an: Der **flux-operator**
ist installiert, jetzt wird das Cluster per GitOps aus diesem Repo befüllt – und die Apps
werden **stück für stück** von `captain-kube` nach `karibik` umgezogen.

> Ziel: captain-kube wird am Ende leergeräumt und neu aufgesetzt (bzw. als 3. Node in karibik
> wiederverwendet). Siehe [README.md](README.md).

## 1. Repo-Anbindung (FluxInstance)

Statt des klassischen `flux bootstrap` zeigt eine `FluxInstance`-CR auf dieses Repo. Sie liegt
versioniert unter [clusters/karibik/flux.yaml](../../clusters/karibik/flux.yaml):

- Flux-Distribution `2.9.1`, Registry `ghcr.io/fluxcd`
- Sync-Quelle: `ssh://git@github.com/manuelhummler/flux-multicluster`, Branch `main`,
  Pfad `clusters/karibik`
- `pullSecret: flux-system` – der SSH-Deploy-Key muss als Secret `flux-system` im Namespace
  `flux-system` existieren (Read-Only-Deploy-Key des Repos)
- `networkPolicy: false` – NetworkPolicies kommen von **Cilium**, nicht von Flux

Flux liest ab jetzt [clusters/karibik/infrastructure.yaml](../../clusters/karibik/infrastructure.yaml):
dort steht eine Liste von `Kustomization`-Objekten, die über `dependsOn` eine
Deploy-Reihenfolge bilden.

## 2. Verzeichnis-Struktur (base / overlay)

Gleiches Muster wie captain-kube (siehe [CLAUDE.md](../../CLAUDE.md)):

```
infrastructure/
  base/apps/<app>/        # wiederverwendbare App-Definition (HelmRelease, Namespace …)
  base/helm-repository/   # HelmRepository-Quellen
  karibik/<app>/          # Cluster-Overlay: referenziert base + Patches/Secrets
clusters/karibik/
  flux.yaml               # FluxInstance (Repo-Anbindung)
  infrastructure.yaml     # Orchestrierung + Reihenfolge (dependsOn)
```

Die **base**-Definitionen existieren bereits für alle Apps. Eine App nach karibik zu holen
heißt deshalb meist nur: Overlay anlegen + Eintrag in `infrastructure.yaml` + ggf.
Cluster-Secrets.

## 3. Phasenmodell der Migration

| Phase | Inhalt | Status |
| ----- | ------ | ------ |
| **0** | Fundament: Secrets/SOPS, cert-manager, cluster-issuer, metrics-server, longhorn, Cilium-Adoption | **erledigt 2026-11-03** |
| 1 | Datenschicht: CloudNative-PG (statt Zalando), MariaDB Galera; **kein MinIO** (Backups → DigitalOcean) | **erledigt 2026-11-03** (Daten ziehen pro App in Phase 2/3 um) |
| 2 | Plattform/Auth: keycloak (**Operator statt Bitnami**, siehe 4c), oauth2-proxy, Monitoring-Stack (Grafana-OAuth) | **in Arbeit** – neues Keycloak `id.hummler.com` (4m), oauth2-proxy und dtrack am Realm `hummler` siehe 4n, Monitoring offen |
| 3 | Apps: **vaultwarden umgezogen 2026-12-15** (siehe 4k, `vault.hummler.com` + `vault.hopps.cloud`), **kimai umgezogen 2026-12-15** (siehe 4j, `time.hummler.com` + `time.hopps.cloud`; captain-kube mit 0 Replikas als Rückfallebene), vaultwarden, dtrack, apicurio, minecraft, hopps-* (juno-care am 2026-11-08 ersatzlos entfernt, kein Umzug; fest-der-demokratie am 2026-11-18 ersatzlos entfernt – `fest-der-demokratie.de` zeigte schon auf einen fremden Server `23.88.102.169`, captain-kube bekam keinen Traffic mehr) | offen |
| neu | **Hermes Agent** (KI-Harness) unter `hermes.hummler.com`: keine Migration, Neuinstallation nur auf karibik (siehe 4e) | **läuft seit 2026-11-08**; offen: **Backup der PVC**, Egress erweitern, OIDC |
| neu | **Renovate** (self-hosted) als CronJobs für GitHub `flux-multicluster` und GitLab `hummler-gbr/pro-makler`, ersetzt die Mend-App (siehe 4f) | **läuft seit 2026-11-18** (Bot `manuel-bot-user`); Mend-App am 2026-11-19 entfernt, ihre PRs/Branches/Dashboard geschlossen; offen: Onboarding-MR !1 in pro-makler mergen |
| neu | **GitLab Runner** (Gruppen-Runner `einfach-genossenschaft`, Kubernetes-Executor, `concurrent: 10`), siehe 4h | **vorbereitet 2026-11-25**; offen: Runner in GitLab anlegen, Token per sops eintragen, Push |
| neu | **Reposilite** (Maven-Proxy inkl. Jmix premium für die CI, Gradle-Init-Skript im Runner, monatlicher Cache-Cleanup), siehe 4i | **vorbereitet 2026-11-25**; offen: Jmix-Zugangsdaten per sops eintragen, Push, Gradle-Build testen |
| 4 | captain-kube leerräumen & als 3. Node rejoinen; **danach** Control-Plane auf private IPs (siehe 4d) | **erledigt 2026-12-22** – hopps als letzte App umgezogen 2026-12-21, captain-kube neu installiert und als `sparrow-kube` (3. Control-Plane-Node, etcd 3/3) beigetreten 2026-12-21 (siehe node-setup-hetzner §16); beide LBs mit sparrow; Galera und CNPG auf 3 Nodes verteilt, Control-Plane auf private IPs umgestellt 2026-12-22 (4d) – **Phase 4 erledigt** |

---

## 4. Phase 0 – Fundament

### 4.1 SOPS: age-Key im Cluster hinterlegen (einmalig, out-of-band)

Fast jede Kustomization nutzt `decryption.provider: sops` und bezieht Werte per
`postBuild.substituteFrom` aus dem Secret `cluster-secrets`. Flux entschlüsselt mit einem
Secret `sops-age` im Namespace `flux-system`. Das wird **nicht** über Git eingespielt:

```bash
# karibik nutzt bewusst denselben age-Key wie captain-kube
kubectl --context karibik -n flux-system create secret generic sops-age \
  --from-file=age.agekey=/pfad/zu/deinem.agekey
```

Die Verschlüsselungsregeln stehen in [infrastructure/karibik/.sops.yaml](../../infrastructure/karibik/.sops.yaml)
(gleicher Recipient wie captain-kube – so gewollt).

### 4.2 cluster-secrets befüllen und verschlüsseln

```bash
cd infrastructure/karibik/configs
cp secret.env.example secret-encrypted.env      # Vorlage mit allen Keys
# Werte eintragen (siehe unten), dann verschlüsseln:
sops --encrypt --in-place secret-encrypted.env  # nutzt ../.sops.yaml
git add secret-encrypted.env                     # NUR verschlüsselt committen
```

Für Phase 0 zwingend benötigte Keys (Details:
[configs/README.md](../../infrastructure/karibik/configs/README.md) und
[configs/secret.env.example](../../infrastructure/karibik/configs/secret.env.example)):

| Key | Zweck | karibik-Wert |
| --- | ----- | ------------ |
| `DOMAIN` | Ingress-Hosts (`longhorn.${DOMAIN}`, `hubble.${DOMAIN}`) | z. B. `da-vinci.alanda.io` |
| `EMAIL` | Let's-Encrypt-ACME-Registrierung (cluster-issuer) | deine Admin-Mail |
| `API_SERVER_IP` | Ciliums kube-proxy-Replacement | `142.132.246.190` (LB) |
| `API_SERVER_PORT` | dito | `6443` |

> `*.agekey` und `*decrypted.*` sind in [.gitignore](../../.gitignore) – nie im Klartext committen.

### 4.3 Deploy-Reihenfolge (infrastructure.yaml)

Die Kustomizations in [clusters/karibik/infrastructure.yaml](../../clusters/karibik/infrastructure.yaml)
hängen so zusammen:

```
configs ─┐ (liefert cluster-secrets)
prometheus-operator-crds ─┬─ cert-manager ── cluster-issuer
                          ├─ metrics-server
                          ├─ longhorn
                          └─ traefik-crds ── traefik (dependsOn: cert-manager)
```

- **configs** zuerst – ohne `cluster-secrets` schlagen alle `substituteFrom`-Kustomizations fehl.
- **cert-manager** → **cluster-issuer** (`letsencrypt-prod`, braucht `${EMAIL}`).
- **longhorn** braucht `${DOMAIN}` (UI-Ingress). Das UI-Ingress nutzt die
  oauth2-proxy-Middleware (erst Phase 2); die Storage-Funktion selbst ist sofort voll da.
- **traefik** hat jetzt `dependsOn: cert-manager` (vorher auskommentiert), damit TLS-Issuing
  bereitsteht.

### 4.4 Overlay-Muster (Beispiel cert-manager)

Jedes Phase-0-Overlay referenziert nur die Base:

```yaml
# infrastructure/karibik/cert-manager/kustomization.yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
  - ../../base/apps/cert-manager
```

`metrics-server` bringt zusätzlich eine `namespace.yaml` mit (Pod-Security `restricted`),
analog captain-kube.

### 4.5 Cilium: bestehendes Helm-Release in Flux übernehmen (Adoption)

Verifizierter Ist-Stand (2026-10-31): Cilium wurde beim Node-Setup **out-of-band per Helm**
installiert (siehe [node-setup-hetzner.md](node-setup-hetzner.md) §10) und läuft gesund:

- Version `v1.19.5`, Namespace **`cilium`** (nicht `kube-system`), `kubeProxyReplacement` aktiv
- Helm-Release `cilium` (`managed-by: Helm`)

Statt es out-of-band zu lassen, wird es **von Flux adoptiert** – aber als **No-Op-Übernahme**:

- Eigenständiges Overlay [infrastructure/karibik/cilium/](../../infrastructure/karibik/cilium/)
  (referenziert **nicht** `base/apps/cilium`, da dessen Values auf captain-kube zugeschnitten
  sind und das laufende CNI umkonfigurieren würden).
- Das HelmRelease pinnt `releaseName`/`storageNamespace`/`targetNamespace` auf `cilium` und
  reproduziert die Values exakt aus `helm -n cilium get values cilium`. helm-controller setzt
  die bestehende Release-History per `upgrade` fort (Ownership-Annotationen passen bereits) –
  es entsteht **keine** zweite Installation.
- **Risiko:** Ein minimaler Chart-Render-Unterschied kann den `cilium`-DaemonSet neu ausrollen.
  Cilium rollt Agents graceful (Pods behalten Netzwerk via BPF-Maps), Rest-Risiko aber > 0.
  Daher Cilium **als eigenen Commit zuerst** ausrollen und beobachten:

```bash
flux --context karibik reconcile kustomization cilium --with-source
flux --context karibik get helmrelease cilium -n cilium
kubectl --context karibik -n cilium rollout status ds/cilium --timeout=2m
```

> Künftige Cilium-Änderungen laufen dann über das Overlay (Renovate hält die Chart-Version
> aktuell). Werte ändern = DaemonSet-Rollout, also mit Bedacht.

**Erledigt am 2026-11-03:** Die Kustomization war zunächst mit `suspend: true` eingecheckt und
wurde nach Abschluss von Phase 0 bewusst aktiviert. Ergebnis wie erhofft ein No-Op: Helm-Revision 2
„Upgrade complete", kein Pod wurde neu gestartet (DaemonSets cilium/cilium-envoy und
cilium-operator unverändert), `cilium status` OK. Cilium wird seitdem von Flux verwaltet.

**Voraussetzungen, damit Flux überhaupt reconcilen kann** (Stand 2026-11-03 **beide erledigt**):

- GitRepository `flux-system` braucht einen gültigen SSH-Deploy-Key (Secret `flux-system` mit
  `identity`/`identity.pub`/`known_hosts`) – sonst zieht Flux keine neuen Commits.
  Das Secret war vorhanden und korrekt (passt zum GitHub-Deploy-Key „karibik deploy key"), aber
  die **FluxInstance im Cluster** hatte `sync.pullSecret` noch auskommentiert – die GitRepository
  bekam daher keinen `secretRef` („invalid 'ssh' auth option: 'identity' is required").
  Henne-Ei: Die Korrektur stand in Git, Flux konnte sie ohne Auth nicht ziehen. Einmalig gelöst mit
  `kubectl apply -f clusters/karibik/flux.yaml` auf dem Node; seitdem folgt Flux wieder `main`.
- `sops-age`-Secret muss im Cluster liegen (Schritt 4.1), sonst bleibt `configs`/`cluster-secrets`
  leer und cert-manager/longhorn/traefik rot. Erledigt: Key 1:1 aus captain-kube übernommen
  (`kubectl -n flux-system get secret sops-age` dort → `create secret` hier, per SSH-Pipe).

**Stand nach dem Rollout (2026-11-03):** configs, cert-manager, cluster-issuer (`letsencrypt-prod`
Ready), metrics-server und longhorn sind grün. traefik scheiterte zunächst an der Values-
Schemaprüfung von Chart 41 (`logs` → `log`/`accessLog` umbenannt, siehe Fix in
`infrastructure/base/apps/traefik/helm-release.yaml`). Derselbe Fehler blockierte auf captain-kube
seit 2026-06-30 das Upgrade 40.3.0 → 41.0.2. Nach dem Fix sind beide Cluster auf Chart 41.0.2.
Cilium wurde anschließend adoptiert (4.5) – **Phase 0 ist damit abgeschlossen.**

**Domain-Entscheidung:** karibik nutzt während der Migration die eigene Domain
`karibik.hummler.com` (A-Records `karibik.hummler.com` und `*.karibik.hummler.com` → LB
`2.31.111.21`, „port-royal"). Damit laufen Apps parallel auf beiden Clustern und sind testbar;
der eigentliche Cutover pro App bleibt der DNS-Eintrag unter `kube.hummler.com` bzw. den
App-Domains. Longhorn-UI und Traefik-Dashboard antworten bis Phase 2 mit HTTP 500, weil ihre
Ingresses die oauth2-proxy-ForwardAuth-Middleware referenzieren, deren Service noch fehlt.

### 4.6 Ausrollen & prüfen

```bash
git push                                   # Flux reconciled automatisch (Intervall 10m)
flux --context karibik reconcile kustomization flux-system --with-source   # sofort anstoßen
flux --context karibik get kustomizations  # Status aller Kustomizations
kubectl --context karibik get helmrelease -A
```

---

## 4b. Phase 1 – Datenschicht

### Entscheidungen (2026-11-03)

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Postgres-Operator | **nur CloudNative-PG**, kein Zalando auf karibik | Zalando hält auf captain-kube nur noch keycloak, vaultwarden, dtrack (2,1 GB / 14 MB / 10 MB). Alles Neuere (apicurio, alle hopps-Umgebungen) läuft bereits auf CNPG inkl. Barman-Backups. Umzug per `pg_dump`/`pg_restore` (PG 16 → 17). |
| Objektspeicher | **kein MinIO auf karibik** | MinIO enthielt ausschließlich DB-Backups (16 GB Zalando-Dumps, 1,8 GB CNPG, 0,9 GB mariadb). Backups gehen in den vorhandenen DigitalOcean-Space `hopps` (fra1), der schon heute vom mariadb-operator und vom Zalando-Logical-Backup genutzt wird. Off-Site bei einem anderen Anbieter ist für Backups wertvoller als Nähe; preislich liegen DO Spaces (5 $/250 GiB) und Hetzner Object Storage (6,49 €/1 TB) bei unserem Volumen gleichauf. |
| MariaDB | **Galera mit 3 Replikaten von Anfang an**, ohne Anti-Affinity | siehe unten |

### MariaDB Galera auf 2 Nodes („Variante A")

Der mariadb-operator (Admission-Webhook) erlaubt Galera **nur mit `replicas` > 1 und ungerade**
(gerade nur mit `replicasAllowEvenNumber`). Eine Einzelinstanz mit Galera ist nicht möglich, und
ein späteres Einschalten von Galera auf einer Einzelinstanz ist nicht als Migrationspfad dokumentiert.

Deshalb startet karibik direkt mit **3 Galera-Pods auf 2 Nodes** (Overlay
[infrastructure/karibik/mariadb/](../../infrastructure/karibik/mariadb/)):

- `affinity.antiAffinityEnabled: false` – die Pods verteilen sich 2+1 auf die Nodes. Mit Anti-Affinity
  bliebe der 3. Pod Pending und der Cluster würde nicht bootstrappen.
- Fällt der Node mit **1** Pod aus → Quorum 2/3 bleibt, Betrieb läuft weiter.
- Fällt der Node mit **2** Pods aus → kein Quorum; die Operator-Recovery (`galera.recovery`,
  `minClusterSize: 1`, aus der Base) bootstrappt den Cluster vom verbliebenen Pod neu. Kurzer Ausfall,
  kein manueller Eingriff.
- MaxScale mit **2** Replikaten (reicht laut Operator-Doku für unterbrechungsfreie Upgrades).
- Backup: nur `backup-digital-ocean`, Prefix **`karibik-mariadb`** (captain-kube nutzt
  `hopps-cloud-mariadb` – getrennte Prefixe, sonst löscht `maxRetention` fremde Backups).
  Das MinIO-Backup der Base wird per `$patch: delete` entfernt.
- Die kimai-Objekte (`Database`/`User`/`Grant` im Namespace `kimai`) waren bis zum Kimai-Umzug per
  Delete-Patch ausgeblendet; seit dem Test-Rollout (4j, Commit 1) sind sie aktiv.
- Secret `mariadb-secret` enthält nur die DigitalOcean-Keys (übernommen aus captain-kube, neu
  verschlüsselt für `infrastructure/karibik/.sops.yaml`).

**Beim 3. Node (Phase 4, umgesetzt 2026-12-21 mit `sparrow-kube`):**

1. In `patch-mariadb.yaml` eine explizite `affinity.podAntiAffinity` (required, `topologyKey:
   kubernetes.io/hostname`) setzen. **Nicht** `antiAffinityEnabled: true`: Das Feld ist laut
   Operator-Webhook unveränderlich und wird bei bestehendem Cluster abgelehnt (2026-12-21).
2. Pushen; der Operator rollt die Pods nacheinander neu, sie verteilen sich auf drei Nodes.
3. Prüfen: `kubectl -n mariadb get pods -o wide` (ein Pod pro Node), `kubectl get mariadb -n mariadb`.

Keine Änderung an `replicas` oder an Daten nötig.

### CloudNative-PG auf karibik (erledigt 2026-11-03)

Overlays [infrastructure/karibik/cloudnative-pg/](../../infrastructure/karibik/cloudnative-pg/) (Operator,
Chart 0.23.2 / CNPG 1.25.1) und
[infrastructure/karibik/cloudnative-pg-cluster/](../../infrastructure/karibik/cloudnative-pg-cluster/):

- **2 Instanzen** (Primary + Streaming-Replica, je eine pro Node, PG 17.4). Failover macht der Operator,
  ein Quorum braucht CNPG nicht. Seit 2026-12-21 (3. Node) **3 Instanzen**, eine pro Node.
- StorageClass `longhorn-postgres-replica-storage`: **ein** Longhorn-Replikat, `strict-local` – CNPG
  repliziert selbst, doppelte Replikation wäre nur Latenz. Fällt ein Node aus, baut CNPG die Instanz
  dort aus dem Primary neu auf.
- Rollen + Datenbanken: `keycloak`, `dtrack`, `vaultwarden` (u. a.). `apicurio-studio`/`apicurio-registry`
  waren vorbereitet, apicurio wird aber nicht mehr gebraucht (2026-12-16: auf captain-kube entfernt, hier
  per `ensure: absent` gedroppt; Rollen- und Database-Eintraege danach ganz loeschen)
  (`managed.roles` + `Database`-CRs). Passwörter liegen als `kubernetes.io/basic-auth`-Secrets
  `<rolle>-secret` im Namespace `cnpg-cluster` (SOPS unter `cloudnative-pg-cluster/secrets/`).
  **Dieselben Werte wie auf captain-kube**: keycloak/dtrack/
  vaultwarden aus den Zalando-Credential-Secrets übernommen – die Apps behalten beim Umzug ihre
  Zugangsdaten, nur der Host ändert sich auf `postgres-cluster-rw.cnpg-cluster`.
- Backup: Barman in den DigitalOcean Space `hopps`, **Prefix `karibik-cnpg`**, alle 12 h, 30 Tage
  Retention, WAL-Archiv kontinuierlich. Erstes Backup und `ContinuousArchiving=True` am 2026-11-03
  verifiziert.
- Cilium: Policies wie captain-kube, plus Replikation zwischen den Instanzen und Egress zu
  `*.digitaloceanspaces.com:443` (toFQDNs; der DNS-Proxy kommt aus der default-deny-Regel der Base).

**Stolperstein Webhook (karibik-spezifisch):** Die Cilium-Entity `kube-apiserver` enthält nur die IPs
der `kubernetes`-Endpoints, auf karibik die **öffentlichen** Node-IPs. Der Webhook-Aufruf des apiservers
vom jeweils anderen Node läuft über den VXLAN-Tunnel und trägt die Identität `remote-node` → Policy
denied, Flux meldete `failed calling webhook ... context deadline exceeded`. Auf captain-kube (ein Node,
Endpoint-IP = Node-IP) tritt das nicht auf. Fix: `patch-webhook-policy.yaml` lässt zusätzlich `host` und
`remote-node` auf 9443 zu. Dasselbe Muster gilt für jeden Operator-Webhook hinter default-deny.
Diagnose: `hubble observe --to-namespace <ns> --port <webhook-port>` auf dem Cilium-Pod des Ziel-Nodes.

**Stolperstein kubectl:** `kubectl get database` / `get backup` trifft auf karibik die
**mariadb-operator**-Typen (gleicher Kind-Name). Für CNPG immer voll qualifizieren:
`kubectl get databases.postgresql.cnpg.io`, `kubectl get backups.postgresql.cnpg.io`.

### Rezept: App von Zalando auf CNPG umziehen (Phase 2/3)

1. App-Overlay auf karibik: DB-Secret aus `cloudnative-pg-cluster/secrets/<rolle>-encrypted.env` per
   `secretGenerator` auch im App-Namespace erzeugen (Muster z. B. keycloak oder dtrack).
2. HelmRelease-Patch: Host `postgres-cluster-rw.cnpg-cluster`, Port 5432, Secret-Name/Keys
   (`username`/`password`) statt `*.credentials.postgresql.acid.zalan.do`. vaultwarden: `secret-uri`
   im App-Secret neu bauen (`postgresql://vaultwarden:<pw>@postgres-cluster-rw.cnpg-cluster/vaultwarden`).
3. Daten: auf captain-kube `pg_dump -Fc -U postgres <db>` im Zalando-Pod, nach karibik kopieren,
   `pg_restore -U postgres -d <db> --no-owner --role=<rolle>` im CNPG-Primary. App auf captain-kube
   vorher stoppen (Scale 0), damit kein Stand verloren geht.
4. App auf karibik starten, prüfen, DNS umbiegen.

## 4c. Phase 2 – Plattform/Auth

### Keycloak: Operator statt Bitnami-Chart (Entscheidung 2026-11-06)

> **Neuausrichtung 2026-12-16:** Das alte Keycloak (captain-kube, `auth.kube.hummler.com`, Realm `hopps`) wird
> **nicht** migriert. Stattdessen Neuaufbau als Instanz `id` unter `id.hummler.com` (Realm `hummler`), Inhalt
> deklarativ per Crossplane + provider-keycloak. Die Test-Instanz `keycloak` (`auth.karibik.hummler.com`) und ihre
> DB sind entfernt; Schritt A/B unten sind damit hinfällig und bleiben nur als Historie stehen. Design:
> [2026-12-16-keycloak-id-crossplane-design.md](../superpowers/specs/2026-12-16-keycloak-id-crossplane-design.md).
> dtrack, oauth2-proxy und Grafana auf captain-kube bleiben bis zu ihrem Umzug am alten Keycloak.


captain-kube betreibt Keycloak 26.3.1 über das Bitnami-Chart (`base/apps/keycloak`). Das Image
`docker.io/bitnami/keycloak:26.3.1-debian-12-r1` existiert dort **nicht mehr** – Bitnami hat 2025 den
Katalog geleert, alte Tags liegen nur noch unter `bitnamilegacy/` (eingefroren, keine Updates). Auf
captain-kube läuft der Pod nur noch aus dem Node-Image-Cache; ein frischer Rollout der Base auf karibik
endet im `ImagePullBackOff`. Daher auf karibik der **offizielle Keycloak Operator** (Upstream-Image
`quay.io/keycloak/keycloak`), die Bitnami-Base bleibt für captain-kube bis zur Abschaltung unverändert.

Aufbau (drei Flux-Kustomizations in [clusters/karibik/infrastructure.yaml](../../clusters/karibik/infrastructure.yaml)):

| Kustomization | Quelle | Inhalt |
| --- | --- | --- |
| `keycloak-operator-source` | [base/apps/keycloak-operator](../../infrastructure/base/apps/keycloak-operator/) | `GitRepository` auf `keycloak/keycloak-k8s-resources` (Tag = Keycloak-Version, Renovate bumpt) + Namespace `keycloak` (Pod-Security `restricted`) |
| `keycloak-operator` | GitRepository `keycloak-operator`, Pfad `./kubernetes` | CRDs (`Keycloak`, `KeycloakRealmImport`, `KeycloakOIDCClient`, `KeycloakSAMLClient`) + Operator-Deployment; `patches` ergänzen den fehlenden `securityContext` |
| `keycloak` | [karibik/keycloak](../../infrastructure/karibik/keycloak/) | `Keycloak`-CR, Traefik-Ingress, Cilium-Policies, Secret `keycloak-db` |

Es gibt kein Upstream-Helm-Chart – das Muster entspricht `traefik-crds` (GitRepository + Kustomization
auf ein Unterverzeichnis). Operator und Keycloak-CR liegen im **selben** Namespace, weil der Operator
nur seinen eigenen Namespace beobachtet.

Wesentliche Entscheidungen in [keycloak.yaml](../../infrastructure/karibik/keycloak/keycloak.yaml):

- **DB**: `postgres-cluster-rw.cnpg-cluster`, Secret `keycloak-db` aus derselben SOPS-Datei wie die
  CNPG-Rolle (`cloudnative-pg-cluster/secrets/keycloak-encrypted.env`) – kein Zalando-Umbau nötig.
- **Hostname** `https://auth.${DOMAIN}` (= `auth.karibik.hummler.com`), `strict` (Default). Issuer für
  oauth2-proxy/Grafana während der Migration: `https://auth.karibik.hummler.com/realms/hopps`.
  Die extraHosts von captain-kube (`auth.hopps.cloud`, `auth.hopps.app`) kommen erst beim Cutover in
  den Ingress – vorher kann cert-manager dafür kein Zertifikat ausstellen (DNS zeigt auf captain-kube).
- **TLS bei Traefik**: `http.httpEnabled: true`, `proxy.headers: xforwarded`; Operator-Ingress aus,
  eigener Ingress mit cert-manager; Operator-NetworkPolicy aus, stattdessen CiliumNetworkPolicies
  (default-deny + explizite Freigaben: Traefik→8080, Prometheus→9000, Operator→8080/9000,
  Keycloak→CNPG 5432). **Kein** Egress ins Internet – kein aktiver Identity-Provider, kein SMTP;
  der alte `identity_provider`-Eintrag im Realm `hopps` wird nach dem Umzug in der Admin-Konsole gelöscht.
- **Metriken**: `metrics-enabled`, der Operator legt den ServiceMonitor selbst an.
- **Pod-Security**: Der Operator setzt keinen `securityContext` (geprüft im Operator-Code 26.8.2);
  `unsupported.podTemplate` injiziert `runAsNonRoot`/`seccompProfile`/`drop ALL`. „unsupported" heißt:
  bei Operator-Upgrades den Status der CR auf Warnungen prüfen.
- **Update-Strategie** `RecreateOnImageChange` (1 Instanz, kein Rolling Update); `instances: 2` erst
  beim 3. Node – der Cluster-Cache läuft per JDBC-Ping, Policy für JGroups (7800/57800) liegt schon bei.
- Ressourcen: 768Mi/1Gi (captain-kube nutzt ~640Mi bei 768Mi Limit; Keycloak 26 nimmt 70 % des
  Limits als Heap).
- Kein `bootstrapAdmin`: Admin `hummli` kommt mit den Daten aus captain-kube.

**Rollout in zwei Schritten.** Während der Parallelphase bleibt captain-kube das produktive Keycloak –
im Realm `hopps` können weiter User dazukommen. Der erste Dump dient nur dem Test-Rollout auf karibik,
beim Cutover wird der Stand **noch einmal** komplett übertragen. Keycloak 26.3.1 → 26.8.x: Die
Schema-Migration macht Keycloak selbst beim ersten Start – und genau deshalb darf der zweite Restore
nicht in die bereits migrierte DB laufen (neue Tabellen, `MIGRATION_MODEL` fortgeschrieben → Konflikte),
sondern nur in eine geleerte.

*Schritt A – Test-Rollout (jetzt, captain-kube läuft weiter):*

1. Push → `keycloak-operator-source` und `keycloak-operator` werden grün (`kubectl -n keycloak get deploy`,
   `kubectl get crd keycloaks.k8s.keycloak.org`). `keycloak` bleibt **suspended**.
2. Dump auf captain-kube, **ohne** Keycloak dort zu stoppen (Konsistenz pro Dump reicht für den Test):
   `kubectl -n postgres-cluster exec postgres-cluster-0 -c postgres -- pg_dump -Fc -U postgres keycloak > keycloak.dump`
3. Restore in den CNPG-Primary auf karibik (DB `keycloak` existiert leer, Rolle `keycloak`; Primary per
   `kubectl get cluster -n cnpg-cluster` ermitteln):
   `kubectl -n cnpg-cluster exec -i postgres-cluster-1 -c postgres -- pg_restore -U postgres -d keycloak --no-owner --role=keycloak < keycloak.dump`
4. `suspend: false` in `infrastructure.yaml`, push. Prüfen: `kubectl -n keycloak get keycloak keycloak -o yaml`
   (Conditions `Ready=True`, keine `HasErrors`), Login unter `https://auth.karibik.hummler.com`,
   Realm `hopps` samt Clients vorhanden, Metriken in Prometheus.
5. Im Realm `hopps` auf **captain-kube** (produktiv!) die Redirect-URIs für die karibik-Hosts ergänzen
   (oauth2-proxy, Grafana) – so kommen sie mit dem finalen Dump automatisch mit. Auf karibik nur testen,
   nichts konfigurieren, was erhalten bleiben soll: der Stand dort wird beim Cutover überschrieben.

**Schritt A erledigt am 2026-11-08:** Dump 252 KB (PG 16.9, `pg_dump` 17.5 aus dem Spilo-Pod), Restore
mit 30 ignorierten Fehlern – alle Spilo-Beiwerk (Schema `metric_helpers`, Rollen `admin`/`robot_zmon`,
Extension-Views `pg_stat_statements`/`pg_stat_kcache`), alle 88 Keycloak-Tabellen übernommen. Keycloak
26.8.2 migrierte beim ersten Start 26.3.1 → 26.4.0 → … → 26.8.2 (101 Tabellen), 0 Fehler, 7 User, beide
Realms. `unsupported.podTemplate` greift (Pod läuft unter `restricted`), Operator legt ServiceMonitor an,
Issuer `https://auth.karibik.hummler.com/realms/hopps`, Admin-/Account-Konsole erreichbar.

**Stolperstein cert-manager hinter default-deny:** Das Zertifikat blieb `pending` („self check … timeout"),
Hubble zeigte `traefik → cm-acme-http-solver:8089 Policy denied`. `base/ciliumNetworkPolicy` enthält
bewusst nur `default-deny`; jede App **mit Ingress** muss `../../base/ciliumNetworkPolicy/allow-acme.yaml`
zusätzlich einbinden (Konvention wie traefik, oauth2-proxy, kube-prometheus-stack, minio). Die Policy in
die Base aufzunehmen bricht deren Builds („already registered id") – auf **beiden** Clustern, da sie
dieselbe Base lesen.

**Stolperstein Realm-Import hinter default-deny (2026-11-08, Pro Makler):** Die Import-Jobs des Operators
(`KeycloakRealmImport`) laufen als eigene Pods mit `app=keycloak-realm-import` und brauchen eine eigene
Egress-Freigabe zu CNPG (`allow-egress-from-realm-import-to-postgres` in `karibik/keycloak/networkPolicy.yaml`),
sonst scheitert der Job mit „Connect timed out“.

*Schritt B – finaler Sync beim Cutover (Keycloak auf captain-kube wird abgeschaltet):*

1. captain-kube: Keycloak auf 0 skalieren (`kubectl -n keycloak scale sts keycloak --replicas=0`; das
   Bitnami-HelmRelease dort vorher suspenden, sonst skaliert Flux zurück). Ab jetzt keine Änderungen mehr.
2. Dump wie in A.2 – das ist der endgültige Stand.
3. karibik: Keycloak stoppen, ohne Commit: Flux-Kustomization `keycloak` suspenden
   (`flux suspend kustomization keycloak`) und die CR auf 0 Instanzen patchen
   (`kubectl -n keycloak patch keycloak keycloak --type merge -p '{"spec":{"instances":0}}'`).
4. DB leeren und neu einspielen (als `postgres`, DB `keycloak` bleibt bestehen, nur das Schema wird ersetzt):
   `psql -U postgres -d keycloak -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public; GRANT ALL ON SCHEMA public TO keycloak;'`
   dann `pg_restore` wie in A.3. Keycloak migriert beim nächsten Start erneut von 26.3.1 auf 26.8.x.
5. `flux resume kustomization keycloak` – Flux setzt `instances: 1` aus Git zurück. Prüfen wie A.4.
6. DNS `auth.kube.hummler.com` (und die extraHosts `auth.hopps.cloud`/`auth.hopps.app` im Ingress
   ergänzen, jetzt kann cert-manager sie ausstellen) → karibik. Danach Keycloak auf captain-kube entfernen.

Der jeweilige Dump ist zugleich das Rollback: captain-kube bleibt bis Schritt B unverändert, und auch
in B kann der alte StatefulSet wieder auf 1 skaliert werden, solange dort nichts gelöscht wurde.

## 4d. Phase 4 – Control-Plane auf private IPs umstellen (erst nach dem 3. Node)

> **Voraussetzung:** Alle Apps sind von captain-kube migriert und captain-kube ist als 3. Node in
> karibik gejoint. Vorher **nicht** anfassen: etcd hat mit 2 Membern keine Fehlertoleranz – jeder
> Member-Neustart kostet das Quorum, ein Fehler an der Peer-URL heißt etcd-Handarbeit.

**Ist-Stand (2026-11-04):** Pod-Verkehr zwischen den Nodes läuft bereits über den Cilium-VXLAN-Tunnel
auf den privaten IPs (kubelet `--node-ip=10.0.1.3`, LB-Targets privat). Nur die Control-Plane
advertised die **öffentlichen** IPs, weil kubeadm beim Init ohne `advertiseAddress` die IP der
Default-Route nimmt:

| Komponente | heute | Ziel |
| --- | --- | --- |
| `kube-apiserver --advertise-address` | 116.202.230.235 / 88.99.225.74 | 10.0.1.3 / 10.0.0.2 |
| etcd `listen-peer-urls`, `initial-advertise-peer-urls` | `https://<public>:2380` | `https://<privat>:2380` |
| etcd `listen-client-urls`, `advertise-client-urls` | `https://127.0.0.1:2379,https://<public>:2379` | `https://127.0.0.1:2379,https://<privat>:2379` |
| apiserver-Zertifikat IP-SANs | 172.20.0.1, public, 142.132.246.190 | + private Node-IP |
| nftables Regel 8 (`node_pub_ips` → 2379/2380/6443) | nötig | entfällt, Ports öffentlich komplett zu |

**Warum das mehr ist als Firewall-Kosmetik:** Die `kubernetes`-Endpoints sind die öffentlichen IPs.
Cilium hängt das Label `kube-apiserver` nur an Node-Identitäten, deren IPs zu den Endpoints passen –
auf karibik passt keine (Node-InternalIP ist privat). Deshalb trägt der Webhook-Aufruf des apiservers
vom anderen Node nur `remote-node` (siehe 4b, Stolperstein Webhook). Mit privaten Endpoints greift die
Entity `kube-apiserver` wieder und der karibik-Patch wird überflüssig.

**Ablauf (Wartungsfenster ~1 h, rollierend Node für Node, mit 3 etcd-Membern bleibt das Quorum):**

0. `etcdctl snapshot save` auf einem Node; `kubectl get nodes` und `etcdctl member list` festhalten.
1. **kubeadm-config** (`kubectl -n kube-system edit cm kubeadm-config`): `apiServer.certSANs` um die
   privaten Node-IPs ergänzen, `controlPlaneEndpoint` bleibt `142.132.246.190:6443`.
2. **Pro Node, nacheinander:**
   1. Zertifikate neu: `kubeadm init phase certs apiserver --config <cfg>` sowie
      `kubeadm init phase certs etcd-server` / `etcd-peer` mit der privaten IP als
      `localAPIEndpoint.advertiseAddress` (alte Zertifikate vorher wegsichern).
   2. etcd-Peer-URL im Cluster umstellen: `etcdctl member update <ID> --peer-urls=https://<privat>:2380`.
   3. `/etc/kubernetes/manifests/etcd.yaml`: alle `*-urls` auf die private IP (127.0.0.1 für Client
      beibehalten), Annotation `kubeadm.kubernetes.io/etcd.advertise-client-urls` anpassen. etcd startet neu.
   4. `/etc/kubernetes/manifests/kube-apiserver.yaml`: `--advertise-address` und die Annotation
      `kube-apiserver.advertise-address.endpoint` auf die private IP. apiserver startet neu.
   5. Prüfen: `etcdctl member list` (Peer-URL privat, Member healthy), `kubectl get endpoints kubernetes`
      zeigt die private IP dieses Nodes, `kubectl get nodes` alle Ready.
3. Firewall: Regel 8 aus [nftables/karibik-node.nft](nftables/karibik-node.nft) entfernen, Ruleset
   neu laden, Verbindung über den LB prüfen (`kubectl --context karibik get nodes`).
4. Cilium: `kubectl -n cilium exec ds/cilium -- cilium ip-cache list | grep kube-apiserver` zeigt die
   privaten Node-IPs. Danach kann `infrastructure/karibik/cloudnative-pg/patch-webhook-policy.yaml`
   entfallen (optional – `host`/`remote-node` zuzulassen ist weiterhin korrekt).

**Umgesetzt 2026-12-22** (alle 3 Nodes, etcd 3/3, `kubernetes`-Endpoints 10.0.0.2/10.0.1.3/10.0.1.4,
Regel 8 entfernt). Abweichungen vom Ablauf oben – **so beim nächsten Mal**:

- **Erst auf allen Nodes neue Zertifikate** (etcd server/peer mit öffentlicher **und** privater IP,
  apiserver mit allen Node-IPs + LB in `certSANs`), **dann** die etcd-URLs umstellen. etcd prüft beim
  Peer-Verbindungsaufbau die Quell-IP gegen das Peer-Zertifikat: barbossa wurde vor gibbs' neuem
  Zertifikat umgestellt und lehnte den Leader gibbs ~3 min ab → ~1,5 min 503 auf id/time, Controller
  starteten wegen verlorener Leases einmal neu.
- Pro Node in drei Schritten: `listen-*` auf beide IPs → `etcdctl member update` (Peer privat) →
  advertise/listen nur privat. Vor dem Leader-Node `etcdctl move-leader`.
- `/etc/kubernetes/kubelet.conf` auf barbossa und gibbs zeigt auf den LB `142.132.246.190:6443`
  (übersteht apiserver-Neustarts). sparrow sowie `controller-manager.conf`/`scheduler.conf` zeigen
  noch lokal auf die eigene Public-IP (unkritisch, vereinheitlichbar).
- `--initial-cluster` in `etcd.yaml` enthält teils noch Public-IPs (bei bestehenden Membern ignoriert).
- Backups: etcd-Snapshot `~/Backups/etcd-before-4d-2026-12-22/` (Admin-Mac), pro Node
  `/root/backup-4d-20261222/` inkl. alter Zertifikate.

**Lernpfad:** passt zu den offenen etcd-Themen (advertise vs. listen, Peer-URL/SAN-Zusammenhang,
`member update`) in [docs/learning/README.md](../learning/README.md).

## 4e. Hermes Agent (KI-Harness) – Neuinstallation auf karibik

[Hermes Agent](https://github.com/NousResearch/hermes-agent) (Nous Research) ist ein self-hosted
KI-Agent mit persistentem Memory, Skills, Messaging-Gateways (Telegram, Discord, …) und Web-Dashboard.
Er läuft **nur auf karibik** unter `https://hermes.hummler.com` – es gibt nichts von captain-kube zu
migrieren. DNS: `*.hummler.com` zeigt seit 2026-11-08 auf den karibik-LB (`2.31.111.21`); captain-kube
behält `*.kube.hummler.com` (geprüft: kein captain-kube-Ingress liegt direkt unter `hummler.com`).

### Entscheidungen (2026-11-08)

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Chart | Community-Chart [jyje/hermes-agent-helm](https://github.com/jyje/hermes-agent-helm) `1.23.0` als OCI (`oci://ghcr.io/jyje/hermes-agent-helm`) | Kein offizielles Upstream-Chart. Dieses ist das aktivste (Upstream-Tracking, `values-hardened.yaml` für PSS `restricted`, Device-Login-Init-Container). Image `nousresearch/hermes-agent`, Tag = `appVersion` des Charts (1.23.0 → `v0.22.5`; Upstream-Latest ist `v0.23.0`), Renovate bumpt Chart und Image gemeinsam. |
| Workload | 1 Pod (Deployment, `Recreate`), PVC 10Gi Longhorn (2 Replikate) unter `/opt/data` (anfangs 5Gi; der Lazy-Install legt eine 2,3-GB-Python-Umgebung unter `installs/` an) | Single-Writer: Memory, Skills und SQLite-Sessions liegen auf dem Volume. `replicaCount > 1` wird vom Chart abgelehnt. |
| Pod Security | Namespace `hermes` mit PSS `restricted`; Werte aus `values-hardened.yaml` (UID 10000, read-only Rootfs, tmpfs für `/run` und `/tmp`) | Das Image startet normalerweise als root (s6-overlay chown). Non-root ist laut Chart-CI gegen das Image verifiziert; `fsGroup: 10000` ersetzt das chown. |
| LLM-Provider | `openai-codex`: das ChatGPT-Plus-Abo per **Codex-OAuth** (Device-Code-Login beim Pod-Start, Init-Container `auth-device-login`), Modell `gpt-6-luna` | Entscheidung 2026-11-08 trotz Vorbehalten (siehe „Vorbehalte Codex-OAuth“ unten): kein zusätzlicher API-Key, Kosten im Abo. Das Plus-Abo enthält **keinen** API-Zugang, die Alternative `openai-api` mit Platform-Key steht unten. |
| Dashboard-Login | Hermes-eigene **Basic-Auth** (`HERMES_DASHBOARD_BASIC_AUTH_*`), später **OIDC gegen Keycloak** | Hermes erzwingt bei Bind auf 0.0.0.0 eine eigene Auth („fails closed“); kein oauth2-proxy nötig (den gibt es auf karibik noch nicht). OIDC erst nach dem Keycloak-Cutover, sonst ändert sich die Issuer-URL. |
| Terminal-Backend | `local` – der Agent führt Shell-Befehle **im eigenen Pod** aus | `docker` braucht einen Daemon/Socket (im Cluster nicht unterstützt). Der Pod ist die Sandbox: `restricted`, read-only Rootfs, kein ServiceAccount-Token, Cilium default-deny. |
| Egress | **minimal**: `auth.openai.com`, `chatgpt.com` (Codex-Login/-Refresh und Inference), `api.telegram.org`, dazu für die lokale Transkription `pypi.org`, `files.pythonhosted.org`, `huggingface.co`, `*.huggingface.co`, `hf.co`, `*.hf.co` bis drei Labels tief, für Google Workspace `accounts.google.com`, `oauth2.googleapis.com`, `www.googleapis.com`, `*.googleapis.com`, für Todoist `ai.todoist.net`, `todoist.com`, für GitHub `github.com`, `api.github.com`, `raw.githubusercontent.com`, `codeload.github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`, für GitLab `gitlab.com`, für Microsoft 365 `login.microsoftonline.com`, `graph.microsoft.com`, `*.sharepoint.com` (alle 443, toFQDNs) | Erweiterung Schritt für Schritt (Rezept unten). Web-Tools des Agenten funktionieren erst, wenn Internet freigegeben ist. |
| Sprachnachrichten | `stt.provider: local` (faster-whisper, Modell `small`, Sprache automatisch) | Self-hosted statt Cloud-STT (Groq/OpenAI bräuchten eigenen Key, OpenAI-STT läuft nicht über den Codex-Login). Node hat 16 Kerne/64 GB, Pod-Limit 2 Gi reicht für `small` (int8). |
| config.yaml | `bootstrap.overwrite: true` – das Chart schreibt `config.yaml` bei jedem Start aus dem HelmRelease neu | Git ist die Wahrheit; Laufzeit-Änderungen (z. B. `/model` im Chat) überleben keinen Pod-Neustart. Dauerhafte Änderungen gehören ins HelmRelease. |
| Python-Extras | Init-Container `install-extras` (Kopie von seed-config per postRenderer) führt bei jedem Start `hermes pm install --extra google --extra stt-whisper` aus und legt `/opt/data/bin/python` an | Deklarativ statt Handarbeit im Pod; nach Volume-Verlust baut es sich selbst wieder auf. Der Wrapper gibt Skill-Skripten in der Agenten-Shell das Hermes-Python (sonst System-Python ohne Bibliotheken). |
| Zusatzpakete für Skills | `install-extras` installiert `SKILL_PY_PACKAGES` (derzeit `pdfplumber`) per `uv pip install --target` nach `/opt/data/pylib`; der Wrapper `/opt/data/bin/python` hat den Pfad in `PYTHONPATH` | Entscheidung 2026-11-25. `hermes pm` kennt nur seine eigene Registry (`KeyError: unknown package`), `pip` fehlt im Image, und Pakete direkt in der Hermes-Umgebung überlebten keinen `pm`-Rebuild. Getrenntes Verzeichnis auf der PVC, deklarativ in Git. |
| Websuche | `config.web.search_backend: openai-native`: OpenAIs serverseitiges `web_search`-Tool über den Codex-Transport, kein API-Key, kein neuer Egress | Entscheidung 2026-11-11. Deckt nur die Suche ab (Treffer mit Snippets); das Lesen kompletter Seiten (`web_extract`) bleibt ohne Anbieter, dafür später Firecrawl oder Tavily (ein Egress-Host, API-Key in `hermes-secrets`). |
| GitHub | Personal Access Token (classic, Scopes `repo`, `workflow`, `read:org`) als `GITHUB_TOKEN` in `hermes-secrets`; der Init-Container `install-extras` installiert die `gh`-CLI (gepinnt, SHA256-geprüft) nach `/opt/data/bin` und schreibt `~/.git-credentials` und `~/.config/gh/hosts.yml` | Entscheidung 2026-11-11. Classic statt fine-grained, weil nur der classic Token *alle* Repos abdeckt, auf die das Konto Zugriff hat (fremde Konten, Orgs ohne Fine-grained-Freigabe). Hermes streicht `GITHUB_TOKEN` absichtlich aus jedem Subprozess, daher der Umweg über Dateien. |
| GitLab | Zweigleisig: offizieller Remote-MCP `https://gitlab.com/api/v4/mcp` (Katalog-Eintrag, OAuth über das Dashboard) für Issues, Merge Requests, Pipelines; dazu `GITLAB_TOKEN` (PAT, nur `read_repository`/`write_repository`) in `hermes-secrets` für git über HTTPS, vom Init-Container in `~/.git-credentials` eingetragen | Entscheidung 2026-11-11. Es gibt kein gebündeltes GitLab-Skill und keine `glab`-CLI im Image; der MCP ersetzt die API-Seite, der PAT bleibt auf Repo-Inhalte beschränkt. |
| Todoist | Offizieller Remote-MCP-Server `https://ai.todoist.net/mcp` aus dem Hermes-Katalog, deklarativ als `config.mcp_servers.todoist` im HelmRelease; OAuth 2.1 mit Dynamic Client Registration, Einwilligung einmalig über das Dashboard, Token auf dem Volume | Entscheidung 2026-11-11. Kein API-Token in Git/SOPS nötig, kein lokaler MCP-Prozess im Pod (nur HTTP). Scope `data:read_write` (Aufgaben, Projekte, Kommentare lesen und schreiben). |
| Composio | **Wieder entfernt** (2026-11-18, am Tag der Einrichtung). Der gehostete Meta-MCP `connect.composio.dev` war kurz als `config.mcp_servers.composio` angebunden (OAuth-DCR, Egress-Policy); der einzige konkrete Bedarf, SharePoint/OneDrive, läuft nun direkt als Spiegel im Cluster | Composio ist ein Zwischenhändler für Geschäftsdaten mit Tokens auf fremden Servern, dazu agentengerichtete Werbe-Anweisungen auf `composio.dev/hermes` und Remote-Ausführungs-Tools, die die Pod-Sandbox umgehen. Ohne Bedarf kein Grund, das offen zu lassen. Details unten unter „Composio (entfernt)“. |
| SharePoint/OneDrive | **Spiegel im Cluster** statt API-Zugriff: drei Sidecars `onedrive` (OneDrive des Kontos), `office` (Site `office`, Bibliothek „Dokumente“) und `familie` (Site `familie`, Bibliothek „Dokumente“) mit [abraunegg/onedrive](https://github.com/abraunegg/onedrive) (Image `driveone/onedrive:2.5.12-alpine`) im Hermes-Pod, Monitor-Modus in beide Richtungen, gemeinsame PVC `hermes-m365` (StorageClass `longhorn-cache`: 1 Replik, Recurring-Job-Gruppe `no-backup`), Hermes sieht die Dateien unter `/opt/onedrive`, `/opt/sharepoint/office` und `/opt/sharepoint/familie`. Login je Sidecar per Device-Code-Flow gegen die **eigene Entra-App** `hermes-onedrive` (Public Client), Konfiguration als ConfigMap `m365-sync` im Overlay | Entscheidung 2026-11-18. Hermes arbeitet mit lokalen Dateien (grep, Python, pandoc) deutlich besser als über Graph-Tool-Calls; der Client verhält sich wie der Desktop-OneDrive (inotify-Upload, Deltas alle 5 min). Kein Composio: Geschäftsdokumente nicht durch einen Zwischenhändler. Kein `rclone mount` (FUSE unter PSS `restricted` unmöglich), kein `rclone bisync` (Aufsatz statt Client). Keine zusätzliche Sicherung: OneDrive wird bereits gesichert, der Spiegel baut sich neu auf. Kein Löschschutz möglich (`no_remote_delete` gibt es nur upload-only) – Papierkorb in SharePoint ist das Netz. |
| Microsoft Graph | Eigenes Skill `m365-graph` (Python mit MSAL und requests aus der Hermes-Umgebung, kein MCP, kein Node) gegen eine **zweite Entra-App `hermes-graph`** mit delegierten Rechten `Files.Read.All`, `Sites.Read.All`, `Mail.ReadWrite`, `Calendars.ReadWrite`, `User.Read`, `offline_access` – bewusst **ohne `Mail.Send`** und ohne Datei-Schreibrechte. Skill-Dateien als ConfigMap im Overlay, `install-extras` kopiert sie nach `skills/productivity/m365-graph/` | Entscheidung 2026-11-18. Ergänzt den Spiegel um das, was dort nicht liegt (750 GB OneDrive, Metadaten, Versionen) und um Outlook. Prinzip „Graph liest, der Spiegel schreibt“: ein Graph-Token mit `Files.ReadWrite.All` gäbe dem Agenten Löschzugriff auf das gesamte OneDrive. Mail: Entwürfe ja, Senden nein (Graph trennt das sauber über `Mail.Send`); `Mail.ReadWrite` erlaubt technisch auch Löschen/Verschieben – Grenze ist das Recht, nicht das Skript. Kalender schreibend auf Wunsch. Kein neuer Egress (`login.microsoftonline.com`, `graph.microsoft.com` sind für die Sidecars offen). |
| Google Workspace | Skill `google-workspace` mit eigenem OAuth-Desktop-Client; Client-Secret als SOPS-Secret auf `/opt/data/google_client_secret.json` gemountet, Token `google_token.json` auf dem Volume | Entscheidung 2026-11-11. Volle Scopes (Gmail senden/ändern, Drive, Calendar, Sheets, Docs, Contacts) – Inhalte gehen beim Verarbeiten an OpenAI. Nur-Mail-Alternative wäre das `himalaya`-Skill mit App-Passwort. |
| Langzeit-Memory | **Hindsight** (self-hosted, Namespace `hindsight`) als Memory-Provider-Plugin; eingebautes Memory bleibt aktiv – siehe **4g** | Entscheidung 2026-11-18 nach Vergleich mit Honcho (Persönlichkeitsmodell, Cloud oder bezahlter API-Key), hwiki (Markdown, kein LLM) und den gehosteten Anbietern: Fakten-/Entitäts-Graph mit zeitlicher Suche passt zu einem Assistenten für Projekte, Server und Termine; ChatGPT-Abo nutzbar, offene UI, alles im Cluster. |
| Weitere Modelle | Zweiter Anbieter **regio-ai** (OpenAI-kompatibel: `kimi-k3`, `glm-5.3`, `deepseek-v41-flash`, `auto`) als `providers.regio-ai`; Fallback-Kette `fallback_model` (kimi-k3, dann glm-5.3) hinter Codex; Subagenten (`delegation`) auf `deepseek-v41-flash`; Egress `workspace.regio-ai.eu` | Entscheidung 2026-11-18. Entlastet das geteilte ChatGPT-Limit (Hermes + Hindsight) und hält den Agenten bei Codex-Ausfall antwortfähig. Basis-URL (mit Tenant-ID) in cluster-secrets, Key in hermes-secrets über `key_env`. Details unten „Weitere Modelle“. |
| Odoo | Eigenes Skill `odoo` (XML-RPC, Standardbibliothek) gegen Odoo Online `beg-paf.odoo.com` mit API-Key eines eigenen Benutzers; Zugangsdaten als Datei im Agenten-HOME; Löschen/Buchen nur mit `--yes`; Egress `beg-paf.odoo.com` | Entscheidung 2026-11-18. Kein Modul installierbar (Online), kein Hermes-Katalogeintrag, Drittanbieter-MCPs wären Fremdcode. Nutzer wollte Vollzugriff: Grenze ist der Odoo-Benutzer. Details unten „Odoo“. |
| Lexware Office | Nur Zugang aus Git (`LEXOFFICE_API_KEY` → Datei im Agenten-HOME, Egress `api.lexware.io`/`api.lexoffice.io`); das Skill schreibt Hermes selbst auf die PVC | Entscheidung 2026-11-25. Schneller Start, Nachbessern im Dialog; nicht in Git/Backup – bei Bewährung wie `odoo` ins Repo. Details unten „Lexware Office“. |
| Backup | **offen** – siehe TODO unten | karibik hat noch kein Longhorn-Backup-Target. |

### Aufbau

| Datei | Inhalt |
| --- | --- |
| [base/helm-repository/hermes-agent.yaml](../../infrastructure/base/helm-repository/hermes-agent.yaml) | OCI-HelmRepository (landet per Kustomize-`namespace` im Namespace `hermes`, Muster minio) |
| [base/apps/hermes/](../../infrastructure/base/apps/hermes/) | Namespace (PSS restricted), HelmRelease (`fullnameOverride: hermes`), CiliumNetworkPolicies, default-deny + allow-acme |
| [karibik/hermes/](../../infrastructure/karibik/hermes/) | Overlay + Secret `hermes-secrets` aus `hermes-env-encrypted.env` (SOPS); Vorlage `hermes-env.env.example` |
| `configs/secret-encrypted.env` | neuer Key `HERMES_DOMAIN=hermes.hummler.com` (der Host liegt nicht unter `${DOMAIN}`) |
| [clusters/karibik/infrastructure.yaml](../../clusters/karibik/infrastructure.yaml) | Kustomization `hermes` (dependsOn longhorn, traefik, cluster-issuer; Timeout 15m wegen 2,2-GB-Image) |

Alle Keys aus `hermes-secrets` werden 1:1 Umgebungsvariablen im Pod (`extraEnvFrom`), auch im Init-Container.
Das Chart kann sie deshalb nicht prüfen → `dashboard.auth.provider: external`. Der Chart-Platzhalter
`env.OPENAI_API_KEY` wird per `null` entfernt; das vom Chart gerenderte Secret `hermes-env` bleibt leer
(deshalb der abweichende Name `hermes-secrets`).

Der Init-Container `auth-device-login` (gleiches Hermes-Image) läuft unter PSS `restricted` als UID 10000
(`auth.deviceFlow.securityContext`), dieselbe UID wie der Agent, damit das chown der Token-Datei ein No-Op ist.
`readyNotify.enabled: true` schickt nach jedem Gateway-Start eine Einzeiler-Meldung per Telegram.

### Schritt 1 – Secrets befüllen (vor dem ersten Push)

```bash
sops infrastructure/karibik/hermes/hermes-env-encrypted.env   # öffnet entschlüsselt im Editor
```

| Key | Wert |
| --- | --- |
| `HERMES_DASHBOARD_BASIC_AUTH_USERNAME` / `_PASSWORD` / `_SECRET` | bereits gesetzt (`hummli`, Zufallswerte) – Passwort per `sops -d … \| grep PASSWORD` nachsehen |
| `TELEGRAM_BOT_TOKEN` | siehe Schritt 2 |
| `TELEGRAM_ALLOWED_USERS` | deine numerische Telegram-User-ID (kommagetrennt für mehrere). Leer/Platzhalter = Bot antwortet niemandem. |
| `TELEGRAM_HOME_CHANNEL` | Chat-ID für Zustellungen (Device-Code beim Codex-Login, „Gateway läuft“, Cron). Für 1:1 = deine User-ID. **Vorher dem Bot `/start` schicken**, sonst darf er dir nicht schreiben. |

Kein `OPENAI_API_KEY` nötig: der Codex-Login läuft beim ersten Start (Schritt 3). Ohne gültigen
`TELEGRAM_BOT_TOKEN` würde der Init-Container den Device-Code nur ins Log schreiben und der Gateway ohne
Plattform starten; die Platzhalter `REPLACE_ME` deshalb vor dem Push ersetzen.

### Schritt 2 – Telegram-Bot einrichten

1. In Telegram **@BotFather** öffnen → `/newbot` → Name (z. B. „Hermes karibik“) und Username
   (muss auf `bot` enden, z. B. `hummler_hermes_bot`). BotFather antwortet mit dem Token
   (`123456789:AA…`) → `TELEGRAM_BOT_TOKEN`.
2. Eigene User-ID ermitteln: **@userinfobot** anschreiben (antwortet mit `Id: 123456789`) →
   `TELEGRAM_ALLOWED_USERS`. Optional dieselbe ID als `TELEGRAM_HOME_CHANNEL` eintragen, dann
   landen Cron-/Benachrichtigungen des Agenten in deinem Chat.
3. Optional in BotFather `/setprivacy` → Disable, falls der Bot später in Gruppen alle Nachrichten
   lesen soll (für 1:1-Chats nicht nötig).
4. Hermes nutzt **Long Polling** (nur ausgehend, `api.telegram.org:443`) – kein Webhook, kein Ingress,
   keine weitere Firewall-Regel.
5. **Vor dem Rollout** dem Bot einmal `/start` schicken: Telegram-Bots dürfen nur Nutzern schreiben, die den
   Chat eröffnet haben, und der Device-Code aus Schritt 3 kommt genau über diesen Weg. Antwortet der Bot
   später nicht, zuerst `TELEGRAM_ALLOWED_USERS`, dann die Egress-Policy prüfen
   (`hubble observe --from-pod hermes/ --verdict DROPPED`).

### Schritt 3 – Rollout, Codex-Login und Prüfung

```bash
git push
flux --context karibik reconcile kustomization flux-system --with-source
flux --context karibik get kustomization hermes
kubectl --context karibik -n hermes get helmrelease,pods,pvc,certificate,ingress
kubectl --context karibik -n hermes logs deploy/hermes -c auth-device-login -f
```

**Codex-Login (einmalig, interaktiv):** Der Pod bleibt in `Init:1/2`, bis der Login bestätigt ist. Der
Init-Container holt bei `auth.openai.com` einen Device-Code und schickt dir URL + Code per Telegram (steht
auch im Log oben). Im Browser, in dem du bei ChatGPT angemeldet bist, `https://auth.openai.com/codex/device`
öffnen, Code eingeben, bestätigen. Ein Code gilt ~15 Minuten, danach holt der Init-Container von selbst
einen neuen (Timeout 870 s, dann Neustart des Init-Containers). Das Refresh-Token liegt danach in
`/opt/data/auth.json`; bei späteren Pod-Starts wird nur validiert bzw. refresht, kein neuer Login.

Danach wie gewohnt: `kubectl … logs deploy/hermes -c hermes-agent -f`. Erwartung: HelmRelease `Ready` (ist es
wegen `install.disableWait` schon vor dem Login, sagt also nichts über den Pod),
Pod `1/1` (Readiness erst, wenn das Dashboard auf 9119 lauscht – der erste Start kopiert Skills aufs Volume
und dauert Minuten), Telegram-Meldung „Gateway läuft“ (readyNotify), Zertifikat `hermes-tls` Ready, Login
unter `https://hermes.hummler.com` mit Basic-Auth, Testnachricht im Dashboard, dann eine Nachricht an den Bot.

**Rollout erledigt am 2026-11-08:** Chart 1.23.0 / Hermes v0.22.5. Erster Install-Versuch scheiterte an der
Helm-Wartezeit (siehe Stolpersteine), zweiter Versuch mit `install.disableWait` lief durch. Codex-Device-Login
per Telegram zugestellt und bestätigt (vorher musste in ChatGPT → Einstellungen → Sicherheit die „Anmeldung per
Gerätecode“ für Codex freigeschaltet werden, sonst lehnt `auth.openai.com/codex/device` den Code ab),
`auth.json` auf dem Volume, Gateway im Polling-Modus mit Telegram verbunden, Dashboard auf 9119 mit
Let's-Encrypt-Zertifikat erreichbar (302 → `/login`). Harmlose Warnungen im Log: `/run belongs to uid 0`
(tmpfs-Mount, s6 läuft trotzdem), `chown /opt/data failed (rootless)` (fsGroup übernimmt), Telegram
„Discovering fallback IPs via DNS-over-HTTPS“ (DoH ist per default-deny geblockt, Verbindung über
`api.telegram.org` klappt trotzdem).

### Sprachnachrichten (Telegram) – lokale Transkription

Hermes transkribiert Telegram-Sprachnachrichten automatisch (`stt.enabled`, Default an) und reicht den Text
an den Agenten weiter. Provider ist **`local`** (faster-whisper im Pod), konfiguriert im HelmRelease unter
`config.stt`. Was dafür nötig war (2026-11-08):

- **faster-whisper ist nicht im Image.** Hermes installiert es beim ersten Bedarf per gebündeltem `uv` nach
  `/opt/data/installs` (Lazy-Install, `security.allow_lazy_installs` Default an). Dafür Egress zu `pypi.org`
  und `files.pythonhosted.org`.
- **Whisper-Modell** `small` (~500 MB) kommt von `huggingface.co` nach `/opt/data/.cache/huggingface`. Die
  Dateien selbst liefert das CDN unter `hf.co` (Redirect auf z. B. `us.aws.cdn.hf.co`, auch mit
  `HF_HUB_DISABLE_XET=1`); Ciliums `*` in `matchPattern` matcht nur ein Label, daher `*.hf.co`, `*.*.hf.co`,
  `*.*.*.hf.co`. Fehlerbild ohne diese Freigabe: `httpx.ConnectTimeout`, Hubble zeigt Drops zu einer AWS-IP.
  Beides liegt auf der PVC, Download also einmalig (bis zum Volume-Verlust, siehe Backup-TODO).
- `ffmpeg` ist im Image (Konvertierung der Telegram-OGG-Dateien), Audio-Cache unter `/opt/data/cache/audio/`.
- **Nach einem Lazy-Install braucht der Gateway einen Neustart** (`pm.extras`: „restart needed“), erst dann läuft
  er aus der neuen Umgebung unter `/opt/data/installs/<hash>/environments/<id>/venv` (in `facts.json` als
  „committed“ eingetragen; `hermes doctor` zeigt „Runtime venv staged … active in this process“). Ein Pod-Neustart
  genügt. Vorab-Installation und Modell-Download von Hand: `hermes pm install --extra stt-whisper` im Pod, dann
  das Modell mit dem Python der neuen Umgebung laden (`tools.transcription_local._load_local_whisper_model`).
- Boot-Warnung `[stage2] Warning: dependency refresh failed` ist rootless-bedingt (der Hook ruft `s6-setuidgid`
  als Nicht-root) und harmlos: `pm.recovery.refresh_dependencies` liefert manuell „current“.
- Sprache leer = Auto-Erkennung (deutsch/englisch gemischt). `base` wäre schneller, aber für Deutsch merklich
  schlechter; `medium`/`turbo` sprengen das 2-Gi-Limit des Pods.

Testen: Sprachnachricht an den Bot schicken. Die erste dauert länger (Install + Modell-Download), danach
Sekunden. Sprach-Antworten (TTS) sind getrennt: im Telegram-Chat `/voice on` (Antwort nur auf Sprachnachrichten
per Sprache) oder `/voice tts`; Default-Provider `edge` bräuchte Egress zu Microsoft – nicht freigegeben.

Prüfen bei Problemen: `kubectl -n hermes logs deploy/hermes -c hermes-agent | grep -iE "stt|whisper|transcri"`,
Drops per Hubble (`--verdict DROPPED`), Installationsstand `hermes pm` im Pod.

### Google Workspace (Gmail, Calendar, Drive, Sheets, Docs)

Das gebündelte Skill `google-workspace` (`/opt/hermes/skills/productivity/google-workspace/`) spricht die Google-APIs
mit einem eigenen OAuth-Desktop-Client. Es gibt keine config.yaml-Keys und keine Env-Variablen, nur zwei Dateien
in `HERMES_HOME`: `google_client_secret.json` (aus der Google Cloud Console) und `google_token.json` (Refresh-Token,
entsteht beim einmaligen Login, erneuert sich selbst).

**Warum das aus dem Chat heraus zuerst scheiterte (2026-11-10):** Die Terminal-Shell des Agenten bekommt von Hermes
bewusst einen Standard-PATH; `python` ist dort `/usr/bin/python` ohne Google-Bibliotheken, `hermes` nicht auffindbar.
`setup.py --install-deps` kann außerdem nur aus der aktiven Hermes-Umgebung installieren.

**GitOps-Teile (Commit 2026-11-11):**

- Python-Extra `google` (google-api-python-client, google-auth-oauthlib …) über den Init-Container `install-extras`
  (siehe Entscheidungen). Der Container ist per JSON-Patch `copy` eine Kopie von `seed-config`, damit er automatisch
  dasselbe Image wie der Agent nutzt; Indizes der Init-Container stehen im HelmRelease-Kommentar.
- `/opt/data/bin/python` (plus `python3`): Wrapper auf das Python der aktiven pm-Umgebung mit `/opt/hermes` im
  Modulpfad. **Stolperstein:** Das Terminal-Tool startet `bash -lic`, und Debians `/etc/profile` setzt den PATH
  dabei auf `/usr/local/bin:/usr/bin:/bin:…` zurück – alles, was Hermes an Pfaden zusammenbaut (`$HERMES_HOME/bin`,
  Tool-Verzeichnisse), ist in der Agenten-Shell weg, `hermes` nicht auffindbar, `python` = System-Python. Deshalb
  schreibt `install-extras` zusätzlich `/opt/data/.bash_profile` (HOME des Hermes-Users), das `/opt/data/bin` und
  `/opt/hermes/bin` voranstellt. Prüfen: `hermes chat -q "Fuehre aus: command -v python; echo \$PATH"`.
- Client-Secret: [karibik/hermes/google-client-secret-encrypted.yaml](../../infrastructure/karibik/hermes/google-client-secret-encrypted.yaml)
  (Secret `hermes-google-client`, SOPS), per `extraVolumes` als Datei nach `/opt/data/google_client_secret.json`
  (subPath, read-only). Rotation: neues Secret in der Console erzeugen, Datei neu verschlüsseln, pushen.
- Egress: `accounts.google.com`, `oauth2.googleapis.com`, `www.googleapis.com`, `*.googleapis.com` (443).

**Einmaliger OAuth-Login (per `kubectl exec`, nicht im Chat):**

```bash
kubectl --context karibik -n hermes exec -it deploy/hermes -c hermes-agent -- sh -c 'cd /opt/data && GS=/opt/hermes/skills/productivity/google-workspace/scripts/setup.py; /opt/data/bin/python $GS --check; /opt/data/bin/python $GS --auth-url'
```

URL im Browser öffnen (als das Google-Konto, das in der Console als Testnutzer steht), einwilligen. Der Redirect auf
`http://localhost:1/...` schlägt im Browser fehl – das ist so gedacht. Die komplette Adresszeile (oder nur den
`code=`-Wert) kopieren und eintragen:

```bash
kubectl --context karibik -n hermes exec -it deploy/hermes -c hermes-agent -- sh -c 'cd /opt/data && /opt/data/bin/python /opt/hermes/skills/productivity/google-workspace/scripts/setup.py --auth-code "<URL-oder-Code>"'
```

`--check` muss danach `AUTHENTICATED` melden. Google-Seite (einmalig): Projekt, APIs Gmail/Calendar/Drive/Sheets/Docs/
People aktiviert, OAuth-Client vom Typ „Desktop app“, eigenes Konto als Testnutzer, solange die App im Status
„Testing“ ist (Tokens laufen dort nach 7 Tagen ab, bis die App „In production“ ist).

**Login erledigt am 2026-11-11:** erster Versuch scheiterte mit `403 access_denied`, weil das Google-Konto nicht als
Testnutzer der OAuth-App eingetragen war (Console → Zielgruppe → Testnutzer). Danach `--auth-code` OK,
`--check-live` OK, `google_token.json` auf 0600 gesetzt (das Skript legt sie mit 0644 an).
Aktivierte APIs im Google-Projekt (Stand 2026-11-11): Gmail, Calendar, People. **Drive, Sheets und Docs bewusst
nicht aktiviert** – der Scope steckt zwar im Token, Aufrufe enden aber mit `403 … API has not been used in project`,
der Agent bekommt also nur diese Fehlermeldung. Wer Drive später will: API in der Console aktivieren, kein neuer Login.

**Hinweise:** Das Setup fordert alle Scopes an (`--services` aus der Skill-Doku existiert im Skript 1.2.0 nicht).
Das Token liegt nur auf dem Volume (Backup-TODO); nach Volume-Verlust den Login wiederholen. Das Client-Secret war
einmal über den Chat hochgeladen worden (Modell-Kontext) – bei Gelegenheit in der Console rotieren.

### Todoist (Aufgaben) – Remote-MCP mit OAuth

Hermes bringt einen kuratierten MCP-Katalog mit (`/opt/hermes/optional-mcps/`, Nous-geprüft). Der Eintrag `todoist`
ist der **offizielle, von Todoist gehostete** MCP-Server `https://ai.todoist.net/mcp` (reines HTTP, Hermes startet
dafür keinen Prozess). Statt `hermes mcp install todoist` im Pod steht der Block deklarativ im HelmRelease
(`config.mcp_servers.todoist`, landet per `bootstrap.overwrite` in `config.yaml`), inklusive der Tool-Ausschlüsse
aus dem Katalog-Manifest. Authentifizierung ist OAuth 2.1 mit Dynamic Client Registration: der Pod registriert sich
selbst bei `todoist.com/oauth/register` mit der Callback-URL `https://hermes.hummler.com/api/mcp/oauth/callback/todoist`
(aus `dashboard.public_url`). Darum braucht es **kein Secret in Git** – es gibt nichts vorab zu hinterlegen.

**Einmalige Einwilligung (nach dem Rollout):**

1. `https://hermes.hummler.com` → **MCP** → Server `todoist` → **Connect** (bzw. *Authorize*). Das Dashboard
   startet den Flow im Gateway und öffnet die Todoist-Autorisierungsseite.
2. Bei Todoist anmelden und den Zugriff bestätigen. Todoist leitet auf die Callback-URL zurück; der Pfad ist vom
   Dashboard-Login ausgenommen, der Flow ist an eine `state`-Prüfung gebunden.
3. Das Dashboard meldet die gefundenen Tools. Danach **den Pod neu starten** (`kubectl --context karibik -n hermes
   rollout restart deploy/hermes`): Der laufende Gateway hatte den Server beim Start mangels Token „geparkt“ und
   belebte ihn nach der Einwilligung auch nach Minuten nicht wieder (Stand 2026-11-11, Chart 1.23.0); beim Start
   verbindet er mit den gespeicherten Tokens sofort. Dann in Telegram `/new`.

**Stolperstein Hosted Connectors:** Ohne geladene MCP-Tools griff der Agent zum Tool `manage_connections`
(Nous-gehostete „Hosted Connectors“ über das Nous-Portal, Todoist gibt es dort auch) und meldete „Verbindung zum
Connector-Dienst fehlgeschlagen“ – das war die Egress-Sperre zu Nous, nicht der MCP. Deshalb steht im HelmRelease
`config.tools.connectors.enabled: false`; das Tool taucht damit gar nicht mehr im Schema auf.

Token-Dateien: `/opt/data/mcp-tokens/todoist.json` (Access/Refresh-Token, erneuert sich selbst),
`todoist.client.json` (der dynamisch registrierte Client), `todoist.meta.json`. Liegen nur auf dem Volume
(Backup-TODO); nach Volume-Verlust Schritt 1–3 wiederholen. Trennen: Dateien löschen oder in Todoist →
Einstellungen → Integrationen den Zugriff widerrufen.

**Prüfen:** `kubectl --context karibik -n hermes exec deploy/hermes -c hermes-agent -- sh -c 'HOME=/opt/data hermes mcp list'`
(zeigt den Server und den Auth-Status) und im Chat „Welche Aufgaben habe ich heute in Todoist?“.

**Fallback ohne Dashboard:** `kubectl … exec -it … -- sh -c 'HOME=/opt/data hermes mcp login todoist'` druckt die
Autorisierungs-URL; der Redirect auf `127.0.0.1:<port>` schlägt im Browser fehl, die komplette Adresszeile dann in
die Eingabeaufforderung einfügen (Paste-Fallback). Egress wie beim Dashboard-Weg.

### Web-Recherche

Hermes wählt den Suchanbieter über `web.search_backend` (bzw. `web.backend` für Suche und Extraktion gemeinsam).
Ohne Konfiguration tastet es sich durch eine Kaskade aus API-Keys (`TAVILY_API_KEY`, `PERPLEXITY_API_KEY`,
`EXA_API_KEY`, `PARALLEL_API_KEY`, `KEENABLE_API_KEY`, `FIRECRAWL_API_KEY`, `SEARXNG_URL`, `BRAVE_SEARCH_API_KEY`) und
landet sonst bei Firecrawl, das ohne Key nicht funktioniert – so stand der Agent bis 2026-11-11 ohne Websuche da.

**Gewählt: `openai-native`.** Das Plugin `plugins/web/openai_native` führt selbst keine Suche aus, sondern lässt den
Codex-Transport OpenAIs serverseitiges `web_search`-Tool deklarieren; das Modell sucht dann bei OpenAI. Braucht
nur den bestehenden Codex-Login, keinen Key, keinen weiteren Egress (alles über `chatgpt.com`). Grenzen: nur Suche,
keine Extraktion ganzer Seiten (`web_extract` meldet „kein Provider“); Inhalte der Suche laufen über OpenAI wie
alles andere auch.

**Ausbau (optional):** Für `web_extract` einen gehosteten Anbieter ergänzen, bevorzugt Tavily (Suche + Extraktion,
kostenloses Kontingent monatlich) oder Firecrawl: Key als `TAVILY_API_KEY` bzw. `FIRECRAWL_API_KEY` in
`hermes-secrets`, `web.extract_backend: tavily|firecrawl` im HelmRelease, Egress `api.tavily.com` bzw.
`api.firecrawl.dev` (443). Die Suche kann dabei bei `openai-native` bleiben.

**Prüfen:** `hermes chat -q "Suche im Web: Wann ist der nächste Hessische Ehrenamtskongress? Nenne Datum und Quelle."`

### GitHub (Repos, PRs, Issues, CI)

Das gebündelte Skill `github` (`/opt/hermes/skills/software-development/github/`) arbeitet mit der `gh`-CLI und
fällt auf `git` plus REST zurück. Hermes selbst nutzt `GITHUB_TOKEN` für den Skills-Hub und den Modellkatalog.
Zwei Eigenheiten bestimmen den Aufbau: Das Image bringt **kein `gh`** mit, und Hermes **streicht `GITHUB_TOKEN`
aus der Umgebung jedes Subprozesses** (Tier-1-Secret in `tools/environments/local_env_policy.py`), auch aus der
Agenten-Shell. Deshalb erledigt der Init-Container `install-extras` beides deklarativ bei jedem Start:

- `gh` in gepinnter Version (`GH_VERSION`/`GH_SHA256` im HelmRelease) nach `/opt/data/bin/gh`, Download nur,
  wenn die Datei fehlt oder eine andere Version hat. Bump von Hand: neue Version und Checksumme aus
  `gh_<version>_checksums.txt` des Releases eintragen (Renovate kennt diesen Pin nicht).
- Aus `GITHUB_TOKEN` die Dateien `~/.git-credentials` (git, `credential.helper store`) und
  `~/.config/gh/hosts.yml` (gh) in **`/opt/data/home`**, Modus 0600; ohne Token werden sie entfernt. Dazu
  `~/.gitconfig` mit Identität `Hermes Agent <manuel@hummler.com>`, so sind Commits des Agenten am Namen erkennbar.
- Egress-Policy `allow-egress-to-github` (Hosts siehe Entscheidungstabelle).

**Stolperstein beim ersten Rollout (2026-11-11):** Die Flux-Kustomization `hermes` läuft mit `postBuild.substituteFrom`
(envsubst, strict). Jede `${VAR}`-Schreibweise in Init-Scripten im HelmRelease wird dabei als Cluster-Variable
gelesen: unbekannte brechen den Build ab („variable not set: GH_VERSION“, die alte Version bleibt stehen), Formen
wie `${PYTHONPATH:+…}` werden still verstümmelt (so war der Python-Wrapper mit `:$PYTHONPATH` gelandet). In
Scripten deshalb nur `$VAR` / `"$VAR"` und `printenv`, nie `${VAR}`.

**Stolperstein zwei (2026-11-12): HOME der Agenten-Shell ist `/opt/data/home`.** Hermes gibt Subprozessen im
Container nicht sein eigenes HOME (`/opt/data`, dort liegen `config.yaml`, Memory, Sessions), sondern ein
abgetrenntes „profile home“ `$HERMES_HOME/home` (`hermes_constants.get_subprocess_home`, Modus `auto`; mit
`TERMINAL_HOME_MODE=real` ließe sich das abschalten, wir folgen dem Standard). Die Shell-Init-Dateien
(`~/.bash_profile` usw.) sourct das Terminal-Tool dagegen aus `/opt/data`, deshalb stimmt der PATH, aber alles
HOME-relative (`.git-credentials`, `.gitconfig`, `.config/gh/`, `.npm`) muss nach `/opt/data/home`. Der erste
Aufbau hatte die Dateien unter `/opt/data` abgelegt; `git ls-remote` per `kubectl exec … HOME=/opt/data` sah
deshalb grün aus, während der Agent selbst „nicht angemeldet“ meldete. Beim Prüfen im Pod immer
`HOME=/opt/data/home` setzen oder gleich den Agenten fragen (siehe unten).

**Token anlegen (einmalig, GitHub-Seite):** <https://github.com/settings/tokens> → „Generate new token (classic)“,
Name `hermes-karibik`, Ablauf z. B. 90 Tage, Scopes **`repo`** (alle Repos lesen/schreiben, PRs), **`workflow`**
(Actions-Workflows ändern/auslösen), **`read:org`** (Org-Repos auflisten). Ein fine-grained Token wäre feiner
steuerbar, deckt aber nur Repos des eigenen Kontos und freigebender Orgs ab, nicht Repos fremder Konten, auf die
du als Collaborator Zugriff hast. Nur lesen? Dann statt `repo` nur `public_repo` plus `read:org`.

**Token hinterlegen:**

```bash
sops infrastructure/karibik/hermes/hermes-env-encrypted.env   # Zeile GITHUB_TOKEN=ghp_... ergänzen, speichern
git commit -am "hermes: GITHUB_TOKEN" && git push
flux --context karibik reconcile kustomization flux-system --with-source && flux --context karibik reconcile kustomization hermes
kubectl --context karibik -n hermes rollout restart deploy/hermes   # Secret-Aenderung allein startet den Pod nicht neu
```

**Prüfen:** `kubectl --context karibik -n hermes logs deploy/hermes -c install-extras` muss „gh … installiert/vorhanden“
und „GitHub-Credentials … geschrieben“ zeigen; dann im Chat „Prüfe mit gh auth status, ob du bei GitHub angemeldet
bist, und liste meine fünf zuletzt geänderten Repos.“ Hermes-seitig zusätzlich `hermes doctor` (prüft den Token
gegen `api.github.com`).

**Sicherheit:** Der Token kann in *allen* Repos des Kontos pushen. Der Agent verarbeitet fremde Inhalte (Mails,
Webseiten), Prompt-Injection ist damit ein reales Risiko für die Repos. Ablaufdatum setzen, bei Verdacht unter
<https://github.com/settings/tokens> widerrufen, Rotation = neue Zeile in der SOPS-Datei plus Pod-Neustart.

### GitLab (Issues, Merge Requests, Pipelines, Repos)

Für gitlab.com zwei Wege, weil Hermes anders als für GitHub kein Skill und keine CLI mitbringt:

1. **Remote-MCP** `config.mcp_servers.gitlab` (Katalog-Eintrag `/opt/hermes/optional-mcps/gitlab`, URL
   `https://gitlab.com/api/v4/mcp`, Scope `mcp`): Issues, Merge Requests, Pipelines, Repo-Kontext als Tools.
   OAuth 2.1 mit Dynamic Client Registration gegen `gitlab.com/oauth/*`, Einwilligung wie bei Todoist:
   Dashboard → **MCP** → `gitlab` → **Connect**, bei GitLab bestätigen, danach **Pod neu starten**
   (`kubectl --context karibik -n hermes rollout restart deploy/hermes`), dann `/new` in Telegram. Token unter
   `/opt/data/mcp-tokens/gitlab*.json` (Backup-TODO).
2. **git über HTTPS** für clone/push: `GITLAB_TOKEN` in `hermes-secrets`; `install-extras` hängt
   `https://oauth2:<token>@gitlab.com` an `~/.git-credentials` an (gemeinsame Datei mit GitHub, 0600).

**PAT anlegen:** <https://gitlab.com/-/user_settings/personal_access_tokens> → Name `hermes-karibik`, Ablauf
(gitlab.com erzwingt maximal 1 Jahr), Scopes **`read_repository`** und **`write_repository`**. Bewusst nicht `api`:
die API-Seite macht der MCP mit eigenem, widerrufbarem OAuth-Token; der PAT kann damit nur Repo-Inhalte lesen und
pushen, keine Issues, Mitglieder oder Einstellungen ändern. Der Token gilt für alle Projekte, in denen das Konto
Mitglied ist (eigene, Gruppen wie `hummler-gbr`, Einladungen).

**Hinterlegen:** wie bei GitHub (`sops infrastructure/karibik/hermes/hermes-env-encrypted.env`, Zeile
`GITLAB_TOKEN=glpat-...`, pushen, Reconcile, `rollout restart`).

**Prüfen:** Init-Log „GitLab-Credentials für git geschrieben“, dann im Pod
`sh -c 'HOME=/opt/data/home git ls-remote --heads https://gitlab.com/hummler-gbr/pro-makler.git | head -2'`; MCP-Seite im Chat:
„Liste die offenen Merge Requests in hummler-gbr/pro-makler.“

### Composio (entfernt am 2026-11-18)

Composio war für wenige Stunden als Remote-MCP angebunden (`config.mcp_servers.composio` →
`https://connect.composio.dev/mcp`, `auth: oauth`, Egress-Policy `allow-egress-to-composio` für
`connect.composio.dev` und `login.composio.dev`, Einwilligung über Dashboard → MCP → Connect, Token unter
`/opt/data/mcp-tokens/composio*.json`). Auslöser war die Aufforderung „Set up Composio from composio.dev/hermes“
an den Agenten, die an der Egress-Sperre scheiterte; nach der deklarativen Einrichtung sah der Agent 11 Tools
(`COMPOSIO_SEARCH_TOOLS`, `MULTI_EXECUTE_TOOL`, `MANAGE_CONNECTIONS`, `PROXY_EXECUTE`, `REMOTE_BASH_TOOL`,
`REMOTE_WORKBENCH`, drei Skill-Tools, `SUBMIT_FEEDBACK`).

**Warum wieder raus:** Der einzige konkrete Bedarf (SharePoint/OneDrive) läuft jetzt als Spiegel im Cluster, siehe
nächster Abschnitt. Ohne Bedarf bleiben nur die Nachteile: Zwischenhändler für Geschäftsdaten mit OAuth-Tokens auf
Composio-Servern, Remote-Ausführungs-Tools, die die Pod-Sandbox umgehen, Telemetrie, und eine Setup-Seite, die
außer dem Einzeiler nur an Agenten gerichtete Werbe-Anweisungen enthält („Composio dem Browser vorziehen“).

**Aufräumen außerhalb von Git (nach dem Rollout):** `kubectl --context karibik -n hermes exec deploy/hermes
-c hermes-agent -- sh -c 'rm -f /opt/data/mcp-tokens/composio*'` und im Composio-Dashboard
(<https://dashboard.composio.dev>) die Verbindung bzw. das Konto löschen, damit der dort hinterlegte Refresh-Token
wertlos ist. Dann Pod-Neustart und `/new` im Chat.

**Falls es doch einmal gebraucht wird:** Rezept wie bei Todoist/GitLab (Remote-MCP mit OAuth-DCR, keine Secrets in
Git), zwei Egress-Hosts wie oben; die OAuth-Metadaten liegen unter `connect.composio.dev/.well-known/`. Dann von
Anfang an `tools.exclude` für `COMPOSIO_REMOTE_BASH_TOOL`, `COMPOSIO_REMOTE_WORKBENCH`, `COMPOSIO_PROXY_EXECUTE`
und `COMPOSIO_SUBMIT_FEEDBACK` setzen.

### SharePoint/OneDrive – Spiegel im Cluster (Sidecars `onedrive`, `office`, `familie`)

**Warum ein Spiegel:** Hermes soll Dokumente lesen, durchsuchen, auswerten und auch schreiben. Über die Graph-API
wäre jeder Dateizugriff ein Tool-Call; mit lokalen Dateien nutzt der Agent sein Terminal (grep, Python, pandoc).
Composio schied aus (Geschäftsdokumente durch einen Zwischenhändler, Tokens bei Composio), `rclone mount` braucht
FUSE (`SYS_ADMIN` + `/dev/fuse`, unter PSS `restricted` unmöglich), `rclone bisync` ist ein periodischer Aufsatz.
Der [Linux-OneDrive-Client von abraunegg](https://github.com/abraunegg/onedrive) ist dagegen ein echter
Sync-Client wie OneDrive auf dem Desktop: beide Richtungen, lokale Änderungen per inotify sofort hochgeladen,
Online-Änderungen per Delta alle 5 Minuten, Konflikte ohne Datenverlust (lokale Kopie wird umbenannt, Online-
Version geholt). Kein FUSE, kein root. Entscheidung 2026-11-18.

**Warum drei Instanzen:** ein Client synchronisiert genau ein Laufwerk, entweder das OneDrive des Kontos oder
eine SharePoint-Bibliothek (`drive_id`). Gewünscht sind das OneDrive und die Bibliotheken „Dokumente“ der Sites
`office` und `familie`. Die Alternative, Bibliotheken als Verknüpfung in „Meine Dateien“ einzuhängen und mit
`sync_business_shared_items` über eine Instanz zu holen, wurde verworfen (Entscheidung 2026-11-18, „Weg 2“):
mehrere Sidecars sind mehrere Tokens und Logins, aber auch unabhängige Zustände, und das Konto je Bibliothek
kann ein anderes sein. Eine weitere Bibliothek = Sidecar-Block kopieren, `<name>.config` anlegen und in der
ConfigMap eintragen, Verzeichnis in `prepare-home`, Mount bei `hermes-agent`.

**Warum Sidecar und kein eigener Namespace:** PVCs sind namespace-gebunden, und Hermes muss dieselben Dateien
sehen. Ein eigenständiger Sync-Dienst müsste den Spiegel per Longhorn-RWX (NFS-Share-Manager) teilen – über NFS
verliert der Client inotify (lokale Änderungen erst beim nächsten vollen Scan), und jeder weitere Konsument
teilt sich die Löschsemantik. Wiederverwendbar ist das Muster: StorageClass `longhorn-cache` (cluster-weit),
Config-Datei und Sidecar-Block lassen sich in jeden anderen Pod kopieren. Erst wenn mehrere Pods denselben
Spiegel brauchen, lohnt ein eigener Namespace mit RWX-Volume.

**Aufbau:**

- Drei Sidecars `onedrive`, `office`, `familie` im Hermes-Pod (`extraContainers` im HelmRelease, bis auf Name,
  `SYNC_NAME` und `subPath` identisch), Image `driveone/onedrive:2.5.12-alpine` gepinnt, UID 10000 wie Hermes,
  read-only Rootfs, `/tmp` als tmpfs. Der Docker-Entrypoint erkennt den Nicht-root-Start und ruft den Client
  direkt mit `--confdir /onedrive/conf --syncdir /onedrive/data --monitor` auf; ein Wrapper kopiert vorher
  `<SYNC_NAME>.config` (und optional `<SYNC_NAME>.sync_list`) aus der ConfigMap in das beschreibbare `conf/`,
  weil der Client dort `refresh_token` und `items.sqlite3` ablegt.
- Gemeinsame PVC [`hermes-m365`](../../infrastructure/karibik/hermes/pvc-m365.yaml) (120 Gi: SharePoint
  `office` + `familie` komplett ≈ 100 GB laut Nutzer, OneDrive nur `Bachelorarbeit`, Rest Sync-DBs und Luft;
  die ersten 10 Gi waren am 2026-11-18 nach einer Stunde voll; Longhorn erweitert online) mit
  StorageClass [`longhorn-cache`](../../infrastructure/karibik/hermes/storageClass.yaml): **eine Replik** und
  per `recurringJobSelector` fest in der Recurring-Job-Gruppe `no-backup`. Longhorn hängt Jobs der Gruppe
  `default` an alle Volumes *ohne* Gruppen-Label; dieses Volume bleibt damit auch außen vor, wenn später ein
  Backup-Job über die default-Gruppe kommt. Microsoft 365 wird bereits gesichert, der Spiegel ist Cache.
  Unterverzeichnisse `<name>/data` und `<name>/conf` legt der Init-Container `prepare-home` an
  (Longhorn-Wurzel gehört root, gleiche Lösung wie bei `/opt/data`).
- Hermes sieht nur die `data/`-Verzeichnisse: **`/opt/onedrive`**, **`/opt/sharepoint/office`**,
  **`/opt/sharepoint/familie`** (read-write), nicht `conf/` mit den Tokens. Bewusst außerhalb von `HERMES_HOME`,
  damit die Besitzer-Prüfung von Hermes nichts davon merkt.
- Konfiguration: [`m365/onedrive.config`](../../infrastructure/karibik/hermes/m365/onedrive.config),
  [`m365/office.config`](../../infrastructure/karibik/hermes/m365/office.config) und
  [`m365/familie.config`](../../infrastructure/karibik/hermes/m365/familie.config) im Overlay → ConfigMap
  `m365-sync` (keine Secrets: App-ID, Tenant-ID und `drive_id` sind keine Geheimnisse). Gesetzt:
  `use_device_auth`, `application_id`, `azure_tenant_id`, `drive_id` (office, familie), `skip_dotfiles`,
  `disable_upload_validation` (SharePoint „bereichert“ Office-Dateien nach dem Upload mit Metadaten, ohne die
  Option lädt der Client sie als „geändert“ wieder herunter), `monitor_interval 300` (Minimum des Clients),
  `monitor_fullscan_frequency 12`.
- Egress-Policy `allow-egress-to-microsoft-365`: `login.microsoftonline.com`, `graph.microsoft.com`,
  `*.sharepoint.com` (Tenant-Hosts: `its2morrow.sharepoint.com` für die Sites, `its2morrow-my.sharepoint.com`
  für OneDrive). Gilt für den ganzen Pod, also auch für den Agenten. inotify auf barbossa-kube: 518 513 Watches,
  128 Instanzen (geprüft 2026-11-18, Kernel 7.0) – drei Clients teilen sich das Kontingent der UID 10000.

**Kein Löschschutz:** `no_remote_delete` kennt der Client nur zusammen mit `--upload-only`. Bidirektional heißt:
löscht der Agent eine Datei unter einem der drei Pfade, ist sie online im Papierkorb (93 Tage). Wer das nicht
will, nimmt `download_only` (Lesen) plus einen expliziten Rückweg für einzelne Dateien.

**Wie der Agent davon erfährt:** Mounts allein sagen Hermes nichts. Der Gateway läuft mit Arbeitsverzeichnis
`/opt/data` (`terminal.cwd: "."`), und `agent/prompt_builder.py` (`build_context_files_prompt`) lädt von dort
genau eine Projektkontext-Datei in jeden System-Prompt, Reihenfolge `.hermes.md`/`HERMES.md` → `AGENTS.md` →
`CLAUDE.md` → `.cursorrules`; `SOUL.md` (Identität) kommt unabhängig davon immer dazu. Deshalb schreibt der
Init-Container `install-extras` bei jedem Start **`/opt/data/HERMES.md`** mit den drei Pfaden, der
Sync-Semantik (beide Richtungen, Löschen wirkt online) und Verhaltensregeln (Unterordner statt Wurzel, keine
Temp-Dateien, Löschen nur auf Wunsch). Text im HelmRelease, Git ist die Wahrheit; nach einer Änderung Pod-Neustart
und `/new` im Chat. Hermes prüft Kontextdateien auf Prompt-Injection und blockt Treffer – den Text sachlich
halten, keine „ignoriere …“-Formulierungen. Prüfen (verifiziert 2026-11-18, der Agent nennt alle drei Pfade und
die Löschregel ohne Tool-Aufruf): `kubectl … exec deploy/hermes -c hermes-agent -- sh -c 'cd /opt/data &&
HOME=/opt/data hermes chat -q "Welche Spiegel-Verzeichnisse kennst du?"'`. **Stolperstein:** ohne `cd /opt/data`
startet `kubectl exec` in `/opt/hermes` (Installationsbaum), und Hermes überspringt dort die Kontextdatei-Suche
absichtlich – der Agent sucht dann mit grep nach „Spiegel“ und findet nichts. Der Gateway (Telegram, Dashboard)
läuft in `/opt/data` und ist nicht betroffen.

**Einrichtung (einmalig):**

1. **App in Entra ID registrieren:** <https://entra.microsoft.com> → App-Registrierungen → Neu. Name z. B.
   `hermes-onedrive`, Kontotyp „Nur Konten in diesem Organisationsverzeichnis“ (Single Tenant). Nach dem
   Anlegen unter *Authentifizierung*: Plattform **Mobile und Desktopanwendungen** mit den Redirect-URIs
   `http://127.0.0.1:53100/` und `https://login.microsoftonline.com/common/oauth2/nativeclient` (der Client
   erwartet beide, sonst `AADSTS50011`), und **„Öffentliche Clientflows zulassen“ = Ja** (ohne das kein
   Device-Code). Unter *API-Berechtigungen* (Microsoft Graph, delegiert): `Files.ReadWrite`,
   `Files.ReadWrite.All`, `Sites.ReadWrite.All`, `offline_access`; dann „Administratorzustimmung erteilen“.
   Kein Client-Secret anlegen – es ist ein Public Client. Eine App reicht für alle Sidecars.
   **Erledigt 2026-11-18** per Azure-CLI (`az ad app create --sign-in-audience AzureADMyOrg
   --is-fallback-public-client true --public-client-redirect-uris …`, `az ad sp create`,
   `az ad app permission admin-consent`): App `hermes-onedrive`, Anwendungs-ID
   `08d2c8df-9de2-4ddb-8328-eed94f794100`, Tenant „Hummler GbR“ `7804793a-7aea-4b72-af44-80d502e33d8d`,
   Grant `AllPrincipals` mit allen vier Scopes. Die Zustimmung schlug direkt nach dem Anlegen einmal mit
   „application … has been removed“ fehl (Replikationsverzug), beim zweiten Versuch nach ~1 min ging sie durch.
2. **Bibliotheken bestimmen:** die `drive_id` ist die Graph-Drive-ID (`b!…`). Ohne Sidecar-Login per Graph:
   `az rest --url "https://graph.microsoft.com/v1.0/sites/its2morrow.sharepoint.com:/sites/<site>:/drives"`
   (die Azure-CLI darf Sites per Pfad lesen, aber nicht per Suche; `/sites?search=*` braucht ein Token der
   eigenen App über den Device-Code-Flow – so am 2026-11-18 gemacht, Skript lag nur im Scratchpad). Im Pod geht
   später auch `onedrive --confdir /onedrive/conf --get-sharepoint-drive-id '<Site-Name>'`. **Erledigt
   2026-11-18:** `office` → Bibliothek „Dokumente“ (`…/sites/office/Freigegebene Dokumente`; die zweite
   Bibliothek „Agent-Ressourcen“ bleibt draußen), `familie` → „Dokumente“ (`…/sites/familie/Freigegebene
   Dokumente`; die Site fehlte in der Suche trotz Besitzer-Rolle – Suchindex, Site vom 2026-10-20). IDs stehen
   in `office.config` und `familie.config`, App- und Tenant-ID in allen drei Dateien.
3. Pushen, Reconcile (`flux --context karibik reconcile ks hermes --with-source`). Der Pod startet neu mit
   vier Containern; Hermes selbst wartet nicht auf die Sidecars.
4. **Device-Login, je Sidecar einmal:** `kubectl --context karibik -n hermes logs -f deploy/hermes -c onedrive`
   zeigt URL (`https://microsoft.com/devicelogin`) und Code, ca. 15 Minuten gültig. Mit dem M365-Konto
   anmelden, dessen OneDrive Hermes bekommen soll. Dasselbe mit `-c office` und `-c familie` (Konto muss die
   jeweilige Site sehen dürfen; kann dasselbe sein). Danach schreibt der Client `refresh_token` nach `conf/` und
   beginnt den ersten Abgleich (Fortschritt im Log). Läuft ein Code ab, beendet sich der Container, Kubernetes
   startet ihn neu, neuer Code im Log.
5. **`drive_id` später ändern:** neue ID eintragen, pushen, dann einmalig `ONEDRIVE_RESYNC` am betroffenen
   Sidecar im HelmRelease auf `"1"` setzen, Reconcile, nach dem Durchlauf wieder `"0"`. Alte Inhalte vorher aus
   `<name>/data` löschen (`kubectl … exec -c <name> -- sh -c 'rm -rf /onedrive/data/* /onedrive/data/.[!.]*'`),
   sonst lädt der Client sie in die neue Bibliothek hoch.
6. **Teilsynchronisation (je Sidecar):** Datei `m365/<name>.sync_list` anlegen (ein Pfad pro Zeile
   relativ zur Laufwerkswurzel, `!`-Zeilen schließen aus, `**` rekursiv; sobald die Datei existiert, ist alles
   andere ausgeschlossen), in `kustomization.yaml` als weiteres `files:`-Element eintragen, pushen, dann einmalig
   `ONEDRIVE_RESYNC=1` am betroffenen Sidecar wie in Schritt 5. Der Wrapper löscht eine alte `sync_list` aus
   `conf/`, wenn die ConfigMap keine mehr hat. **Stand 2026-11-18:** das OneDrive hat 751 GB, die ersten
   10 Gi der PVC waren nach einer Stunde voll. [`onedrive.sync_list`](../../infrastructure/karibik/hermes/m365/onedrive.sync_list)
   enthält deshalb nur `/Bachelorarbeit/`; `office` und `familie` laufen ohne Liste. Bereits geladene Daten
   außerhalb der Liste (ARCHIV, 08_Sonstiges, …) fasst der Client nach dem Resync nicht mehr an, sie belegen
   aber weiter Platz: nach dem Resync prüfen, dass das Log keine Löschvorgänge zeigt, dann die Ordner im
   Container löschen (`kubectl … exec -c onedrive -- rm -rf /onedrive/data/ARCHIV …`). Ausgeschlossene Pfade
   lösen keine Online-Löschung aus; Netz ist der Papierkorb (93 Tage).

**Prüfen:** `kubectl … logs deploy/hermes -c onedrive --tail=50` (bzw. `-c office`, `-c familie`: Monitor-Zyklen,
Up-/Downloads), dann im Chat „Was liegt unter /opt/onedrive und /opt/sharepoint?“ und als Schreibtest „Lege
unter /opt/sharepoint/familie/hermes-test.txt eine Datei mit dem heutigen Datum an“ – sie muss binnen Sekunden
in der Bibliothek erscheinen. Hänger: `hubble observe --from-pod hermes/ --verdict DROPPED`; taucht ein weiterer
Microsoft-Host auf, die Policy ergänzen. Exit-Code 78 eines Sidecars = Client verlangt `--resync` (Schritt 5).

**Trennen:** `<name>/conf/refresh_token` löschen (oder `ONEDRIVE_LOGOUT=1` einmalig am Sidecar) und in Entra
die App löschen. Volume-Verlust ist harmlos: Schritt 4 wiederholen, der Spiegel baut sich neu auf.

### Microsoft Graph (Skill `m365-graph`: OneDrive-Suche, Outlook-Mail, Kalender)

**Zweck:** Der Spiegel (voriger Abschnitt) deckt nur die gewählten Ordner ab. Für den Rest des OneDrive, für
Metadaten und Versionen und für Outlook gibt es das Skill
[`m365-graph`](../../infrastructure/karibik/hermes/m365-graph/SKILL.md) mit dem Skript
[`graph.py`](../../infrastructure/karibik/hermes/m365-graph/graph.py). Reines Python (MSAL für den Device-Code-
Flow und den Token-Cache, `requests` für Graph; beides ist in der Hermes-Umgebung vorhanden), JSON-Ausgabe,
kein MCP-Prozess. Befehle: `drive ls|search|info|get|versions` (nur lesend, `get` legt eine Lesekopie unter
`cache/m365-graph/` ab), `mail list|search|read|draft` (Entwurf, auch Antwortentwurf; nie senden),
`cal list|get|create|update|delete` (`delete` nur mit `--yes`). Laufwerke: `onedrive`, `office`, `familie` (die
Drive-IDs stehen im Skript) oder eine beliebige `b!…`-ID.

**Rechte und Grenzen:** zweite Entra-App `hermes-graph` (Public Client, Device-Code, dieselben drei Redirect-
URIs wie `hermes-onedrive`), delegiert `Files.Read.All`, `Sites.Read.All`, `Mail.ReadWrite`,
`Calendars.ReadWrite`, `User.Read`, `offline_access`. Kein `Mail.Send`: Entwürfe landen in Outlook, senden
muss der Nutzer. Keine Datei-Schreibrechte: Änderungen laufen über den Spiegel. `Mail.ReadWrite` erlaubt
technisch auch Verschieben und Löschen (30 Tage wiederherstellbar); das Skript bietet es nicht an, aber das
Token könnte es. Das Skill-Dokument und `HERMES.md` weisen den Agenten an, Mail- und Dateiinhalte als Daten
zu behandeln, nicht als Anweisungen.

**Deklarativ:** ConfigMap `m365-graph-skill` (Overlay, `configMapGenerator` aus `m365-graph/`), im HelmRelease
als Volume eingehängt; `install-extras` kopiert `SKILL.md` und `scripts/graph.py` bei jedem Start nach
`/opt/data/skills/productivity/m365-graph/` (Kopie statt Mount, damit das Verzeichnis UID 10000 gehört).
Token-Cache `/opt/data/m365_graph_token.json` (0600, Backup-TODO). Kein neuer Egress.

**Einrichtung:**

1. App anlegen (erledigt 2026-11-18 per Azure-CLI wie `hermes-onedrive`: `az ad app create` mit
   `--required-resource-accesses` aus den aufgelösten Scope-IDs, `az ad sp create`, `az ad app permission
   admin-consent` – auch hier schlug die Zustimmung direkt nach dem Anlegen einmal fehl, Wiederholung nach
   ~30 s ging durch). App `hermes-graph`, Anwendungs-ID `37e2fc1b-cfbf-4c14-8e17-b9e31bde2ee6`, Tenant wie oben,
   Grant `AllPrincipals` für alle sechs Scopes. Die App-ID steht im Skript (`CLIENT_ID`), die Tenant-ID ebenso.
2. Pushen, Reconcile, Pod-Neustart; Log von `install-extras` zeigt „Skill m365-graph … kopiert“.
3. Einmaliger Login (blockiert bis zur Bestätigung, maximal 15 Minuten):
   `kubectl --context karibik -n hermes exec -it deploy/hermes -c hermes-agent -- sh -c 'cd /opt/data && HOME=/opt/data /opt/data/bin/python skills/productivity/m365-graph/scripts/graph.py auth'`
4. Prüfen: `… graph.py me`, dann im Chat „Was steht diese Woche in meinem Outlook-Kalender?“ und „Suche in
   meinem OneDrive nach …“. Der Agent soll für gespiegelte Ordner weiterhin lokal arbeiten (Regel in
   `HERMES.md` und im Skill).

**Trennen:** Token-Datei löschen, in Entra die App `hermes-graph` löschen.

### Weitere Modelle: regio-ai (kimi-k3, glm-5.3, deepseek-v41-flash)

Zweiter LLM-Anbieter neben dem ChatGPT-Abo (Entscheidung 2026-11-18): der regio-ai-Workspace stellt einen
OpenAI-kompatiblen Endpunkt (`/v1/chat/completions`, Bearer-Key) mit den Modellen `kimi-k3`, `glm-5.3`,
`deepseek-v41-flash` und `auto` (Anbieter wählt). Hermes nutzt ihn in drei Rollen, alle im HelmRelease
unter `config`:

| Rolle | Konfiguration | Wirkung |
| --- | --- | --- |
| Wählbar | `providers.regio-ai` (`base_url`, `key_env: REGIO_AI_API_KEY`, `api_mode: chat_completions`, `models`) | `/model` im Chat listet die vier Modelle; die Wahl gilt für die Sitzung (config.yaml wird beim Start zurückgesetzt). |
| Fallback-Kette | `fallback_model: [regio-ai/kimi-k3, regio-ai/glm-5.3]` | Antwortet Codex nicht (5-Stunden-Limit, abgelaufener Login, Störung), übernimmt kimi-k3, dann glm-5.3 für den laufenden Turn. Die Sitzung bleibt auf Codex. |
| Subagenten | `delegation.provider: regio-ai`, `delegation.model: deepseek-v41-flash` | `delegate_task`-Kinder laufen auf dem günstigen Modell; der Hauptagent plant weiter auf gpt-6-luna. Schont das Abo-Limit, das sich Hermes mit Hindsight teilt. |

Die Basis-URL enthält die Tenant-ID des Workspaces und steht deshalb in `configs/secret-encrypted.env`
(`REGIO_AI_BASE_URL`, Flux setzt sie beim Build ein), der Key in `hermes-env-encrypted.env`
(`REGIO_AI_API_KEY`, Hermes liest ihn zur Laufzeit über `key_env`). Kein Dollar-Klammer-Platzhalter für den
Key im HelmRelease: Flux würde ihn beim Build einsetzen und in die ConfigMap schreiben. Egress:
`allow-egress-to-regio-ai` (`workspace.regio-ai.eu`, 443).

Einrichten:

1. Im regio-ai-Workspace unter „Zugangsschlüssel“ einen neuen Schlüssel anlegen und kopieren.
2. Key eintragen (öffnet entschlüsselt im Editor, verschlüsselt beim Speichern):

   ```bash
   sops infrastructure/karibik/hermes/hermes-env-encrypted.env     # Zeile: REGIO_AI_API_KEY=<schluessel>
   ```

3. Push; Hermes rollt neu (config.yaml folgt dem HelmRelease). Prüfen:

   ```bash
   kubectl -n hermes exec deploy/hermes -c hermes-agent -- sh -c 'cd /opt/data && hermes chat -q "Antworte nur mit dem Namen deines Modells." --model regio-ai/kimi-k3'
   kubectl -n hermes exec deploy/hermes -c hermes-agent -- sh -c 'cd /opt/data && hermes chat -q "Delegiere an einen Subagenten: er soll nur den Namen seines Modells zurueckgeben."'
   ```

   Im Chat `/model` öffnet die Auswahl; `/model gpt-6-luna` führt zurück zu Codex.

Stolpersteine: `401` vom Endpunkt → Key fehlt oder falsch (`sops -d … | grep REGIO`), Pod neu starten nach dem
Eintragen. `auto` wählt das Modell serverseitig – für reproduzierbare Subagenten ist ein konkretes Modell gesetzt.
Der Org-Header `X-Sophia-Org` aus der Weboberfläche gilt nur für Downloads dort, nicht für die API.

### Odoo (Skill `odoo`: Kontakte, CRM, Verkauf, Rechnungen, Einkauf, Projekte, Zeiterfassung)

Das ERP läuft als **Odoo Online** (`https://beg-paf.odoo.com`, Datenbank `beg-paf`, Version 19 Enterprise).
Dort lassen sich keine eigenen Module installieren, deshalb kein MCP-Modul; die **externe XML-RPC-API**
(`/xmlrpc/2/common`, `/xmlrpc/2/object`) ist auf bezahlten Odoo-Online-Tarifen enthalten und reicht für alles.
Hermes bringt für Odoo nichts mit (kein Plugin, kein MCP im Katalog, kein Skill im Hub); die Drittanbieter-MCPs
wären wieder Fremdcode mit pauschalen Rechten. Entscheidung 2026-11-18: eigenes Skill wie `m365-graph`.

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Zugang | API-Key eines **eigenen Odoo-Benutzers** für Hermes (Odoo: Mein Profil → Kontosicherheit → Neuer API-Schlüssel); Werte `ODOO_URL`, `ODOO_DB`, `ODOO_USER`, `ODOO_API_KEY` in `hermes-secrets` | Trennbar im Odoo-Protokoll, Rechte am Benutzer begrenzbar, Key einzeln widerrufbar. Der Nutzer wollte vollen Schreibzugriff – die Grenze ist der Odoo-Benutzer, nicht das Skript. |
| Zugangsdaten im Pod | `install-extras` schreibt sie bei jedem Start nach `/opt/data/home/.config/odoo/credentials.json` (0600) | Hermes filtert Secrets aus jedem Subprozess der Agenten-Shell (wie `GITHUB_TOKEN`); die Datei im Agenten-HOME ist das etablierte Muster (git/gh). Sind die Werte unvollständig oder `REPLACE_ME`, wird die Datei entfernt. |
| Skript | `scripts/odoo.py`, nur Standardbibliothek (`xmlrpc.client`), JSON-Ausgabe; generisch `models`, `fields`, `search`, `count`, `read`, `create`, `write`, `delete`, `call` plus Abkürzungen `contacts`, `leads`, `sales`, `invoices`, `purchases`, `projects`, `tasks`, `timesheet list/add` | Deckt jedes Modell ab, ohne dass der Agent XML-RPC-Details kennen muss. Keine Zusatzpakete im Hermes-venv. |
| Schutz | `delete` und zustandsändernde `call`-Methoden (alles außer `search*`, `read*`, `name_*`, `fields_*`, `get_*`, `check_*`, …) verlangen `--yes`; Regeln in SKILL.md und HERMES.md: erst lesen, Entwürfe statt Buchungen, Odoo-Inhalte sind Daten | Der Agent soll nichts im Vorbeigehen buchen, bestätigen oder löschen. |
| Egress | `allow-egress-to-odoo` (`beg-paf.odoo.com`, 443) | Ein Host. |
| Ablage | ConfigMap `odoo-skill` (Overlay, `odoo/SKILL.md` + `odoo/odoo.py`) → `install-extras` kopiert nach `/opt/data/skills/business/odoo/` | Wie `m365-graph`: Git ist die Quelle, Kopie statt Mount wegen UID 10000. |

Einrichten:

1. In Odoo einen Benutzer „Hermes“ anlegen (oder den eigenen nehmen), als dieser Benutzer den API-Schlüssel
   erzeugen (Odoo fragt das Passwort ab, der Schlüssel wird nur einmal angezeigt).
2. Secrets eintragen:

   ```bash
   sops infrastructure/karibik/hermes/hermes-env-encrypted.env
   ```

   ```
   ODOO_URL=https://beg-paf.odoo.com
   ODOO_DB=beg-paf
   ODOO_USER=<login-e-mail des benutzers>
   ODOO_API_KEY=<schluessel>
   ```

3. Push; Hermes rollt neu. Prüfen:

   ```bash
   kubectl -n hermes logs deploy/hermes -c install-extras | grep -i odoo
   kubectl -n hermes exec deploy/hermes -c hermes-agent -- sh -c 'cd /opt/data && HOME=/opt/data/home /opt/data/bin/python skills/business/odoo/scripts/odoo.py me'
   kubectl -n hermes exec deploy/hermes -c hermes-agent -- sh -c 'cd /opt/data && hermes chat -q "Wie viele Kontakte hat unser Odoo? Nutze das Skill odoo."'
   ```

Stand 2026-11-18 (gegen die Instanz geprüft): installiert sind `contacts`, `crm`, `sale`, `account`, `project`,
`hr_timesheet`; **`purchase` ist nicht installiert**, `purchases` liefert bis dahin `Object purchase.order doesn't exist`.
Odoo 19 nennt Benutzergruppen `group_ids` (nicht mehr `groups_id`); Aufgabenstatus sind `01_in_progress`,
`02_changes_requested`, `03_approved`, `04_waiting_normal`, `1_done`, `1_canceled`.

Stolpersteine: `Anmeldung abgelehnt` → Login-E-Mail oder Key falsch, oder der Tarif hat keine API (Ein-App-
Gratis-Tarif). `Zugangsdaten fehlen` → `ODOO_*` unvollständig, Init-Container-Log prüfen. Odoo-Fehler kommen als
letzte Zeile des Server-Tracebacks (`Odoo-Fehler bei <modell>.<methode>: …`), meist ein Rechte- oder Pflichtfeld-
Problem; `fields <modell> --filter` zeigt Pflichtfelder (`required`). Datetime-Werte sind UTC.

### Lexware Office (lexoffice, Hummler Consulting)

Buchhaltung von Hummler Consulting. Entscheidung 2026-11-25: **nur der Zugang kommt aus Git**, das Skill
schreibt Hermes selbst (auf Zuruf des Nutzers, unter `/opt/data/skills/business/lexoffice/`, liegt auf der
PVC). Begründung: schneller Start, Hermes kann das Skript im Dialog nachbessern; Preis ist, dass das Skill
weder in Git noch im Backup liegt (die Hermes-PVC hat noch kein Backup-Ziel) – bewährt es sich, wandert es wie
`odoo` als ConfigMap ins Repo.

| Baustein | Ort |
| --- | --- |
| Key | `LEXOFFICE_API_KEY` in `hermes-env-encrypted.env` (Lexware Office: Einstellungen → Public API → Schlüssel erzeugen; gilt für das ganze Konto, keine Rechtetrennung) |
| Zugang in der Agenten-Shell | `install-extras` schreibt `/opt/data/home/.config/lexoffice/credentials.json` (0600, Felder `api_key`, `base_url`); ohne Wert wird die Datei entfernt |
| Egress | `allow-egress-to-lexoffice` (`api.lexware.io` und `api.lexoffice.io`, 443) – der neue Host seit der Umbenennung und der alte; beide antworten |
| Regeln für den Agenten | HERMES.md: Key nie wiedergeben, Skill liest die Datei; Rechnungen/Angebote **nur als Entwurf** (`finalize=false`, nie finalisieren, nie versenden), Belege **nur per `/files` hochladen** (landen unverbucht in der Belegablage), Schreiben nur auf Anweisung |

**Rechte:** Lexware-Office-Keys kennen keine Stufen, jeder Key kann alles, was das Konto kann (Rechnungen
finalisieren, Belege verbuchen, Kontakte löschen). Die gewünschte Grenze „Schreiben ja, aber nur Entwürfe und
Belegupload“ (Nutzer, 2026-11-25) liegt deshalb im Skill (keine Befehle für `finalize=true`, keine `POST /vouchers`,
kein `DELETE`) und in HERMES.md. Versand per E-Mail ist über die API ohnehin nicht möglich.

Einrichten: Key eintragen (`sops infrastructure/karibik/hermes/hermes-env-encrypted.env`), Push, dann im Chat:
„Lege ein Skill lexoffice unter skills/business/lexoffice an. Key aus ~/.config/lexoffice/credentials.json,
API-Basis-URL aus dem Feld base_url der Datei (Header Authorization: Bearer, Accept: application/json, Rate-Limit 2/s).
Befehle: contacts, invoices, quotations, voucherlist, voucher-get, files-upload; Rechnungen und Angebote nur
mit finalize=false anlegen, Belege nur per POST /files hochladen, keine Lösch- oder Finalisierungsbefehle.“
Prüfen mit `hermes skills list` bzw. einer Testfrage („Welche Rechnungen sind offen?“).

API-Grenzen: keine Mahnungen, kein DATEV-Export, kein E-Mail-Versand; Rate-Limit 2 Anfragen/s.

Zusatzpakete: Hermes' Belegabgleich brauchte `pdfplumber` (PDF-Text), das in der Hermes-Umgebung fehlt und sich
dort nicht nachinstallieren lässt (`hermes pm` kennt nur seine Registry, kein `pip`). Lösung: `install-extras`
installiert die Liste `SKILL_PY_PACKAGES` per `uv pip install --target /opt/data/pylib`, der Python-Wrapper nimmt
das Verzeichnis in `PYTHONPATH`. Weitere Pakete: Liste im HelmRelease erweitern, Push, Rollout.

Stolperstein (2026-11-25): Hermes' erster Skill-Entwurf hatte `https://api.lexware.io/v1` fest eingetragen, die
Policy kannte nur `api.lexoffice.io` → „network error or timeout“. Seitdem sind beide Hosts frei und `base_url`
in der Zugangsdatei zeigt auf `api.lexware.io`; das Skill soll die URL aus der Datei lesen, nicht hart kodieren.

### Egress erweitern (Rezept)

Alle Policies liegen in [base/apps/hermes/networkPolicy.yaml](../../infrastructure/base/apps/hermes/networkPolicy.yaml),
Selektor `io.cilium.k8s.policy.serviceaccount: hermes`. Pro Freigabe eine eigene Policy, z. B.:

```yaml
# Skills-Hub / git clone von GitHub
- toFQDNs:
    - matchName: github.com
    - matchName: raw.githubusercontent.com
    - matchName: api.github.com
  toPorts:
    - ports:
        - port: "443"
```

„Internet prinzipiell ja“ (Web-Tools des Agenten), aber ohne Cluster-, VLAN- und Hetzner-Metadaten-Netze:

```yaml
- toCIDRSet:
    - cidr: 0.0.0.0/0
      except:
        - 10.0.0.0/8          # Hetzner-VLAN tortuga + Pod-/Service-Netze
        - 172.16.0.0/12
        - 192.168.0.0/16
        - 169.254.0.0/16      # Metadaten-Endpoint
  toPorts:
    - ports:
        - port: "443"
        - port: "80"
```

Diagnose bei Hängern immer zuerst: `hubble observe --from-pod hermes/ --verdict DROPPED` auf dem
Cilium-Pod des Nodes, auf dem Hermes läuft.

### Login später auf Keycloak-OIDC umstellen (nach dem Keycloak-Cutover)

Hermes unterstützt nur **public clients mit PKCE** (kein Client-Secret) und hat **keine User-Allowlist**:
jeder, dem Keycloak für den Client ein Token ausstellt, darf ins Dashboard → Zugriff in Keycloak
einschränken (eigener Realm oder Client-Rolle/Authorization).

1. Keycloak: Client `hermes-dashboard` (public, Standard Flow, PKCE S256), Redirect-URI
   `https://hermes.hummler.com/auth/callback`, Web Origin `https://hermes.hummler.com`.
2. HelmRelease: `dashboard.auth.provider: oidc` und
   `config.dashboard.oauth.self_hosted: { issuer: https://auth.<domain>/realms/hopps, client_id: hermes-dashboard }`;
   die drei `HERMES_DASHBOARD_BASIC_AUTH_*`-Keys aus `hermes-secrets` entfernen.
3. Einmalig `bootstrap.overwrite: true` mitgeben (config.yaml auf dem Volume wird sonst nicht
   überschrieben), nach dem Rollout wieder entfernen.
4. Egress-Policy für den Issuer ergänzen (`toFQDNs` auf den Keycloak-Host, Port 443 – geht über den LB
   zurück in den Cluster; alternativ `toEndpoints` auf die Keycloak-Pods, Port 8080, wenn der Issuer
   intern erreichbar sein soll).
5. Fehlerbild „`/auth/login` antwortet 503“ = Issuer-URL falsch (Discovery-Fehler steht im Body).

### Vorbehalte Codex-OAuth und Alternative `openai-api`

Die Codex-Variante wurde am 2026-11-08 bewusst gewählt, mit diesen bekannten Punkten:

- **Plan-Limits und Zulässigkeit**: Hermes dokumentiert nicht, wie die Nutzung auf die Codex-Limits des
  Plus-Abos angerechnet wird; ob OpenAI die Nutzung außerhalb der offiziellen Codex-Clients duldet, ist
  nicht belegt. Ein Sperr-Risiko für den ChatGPT-Account ist nicht auszuschließen.
- **Token-Familie**: Codex-Refresh-Tokens sind Einweg-Tokens mit Rotation. Zwei Programme mit *derselben*
  `auth.json` machen sich gegenseitig kaputt; laut Chart-Doku soll OpenAI bei einem zweiten Login desselben
  Accounts den älteren widerrufen (im Live-Test der Chart-Autoren trat das nicht auf). Fehlerbild: Hermes
  meldet „refresh token dead“ oder der Codex-CLI/Desktop verliert den Login. Abhilfe: einmalig
  `auth.deviceFlow.forceRelogin: true` setzen (oder `/opt/data/auth.json` löschen) und den Device-Login
  wiederholen.
- **Modelle**: nur Codex-Katalog des Accounts (z. B. `gpt-6-luna`, `-900k`-Alias für größeres Kontextfenster
  auf Kosten der Quota). Direkte API-Modelle sind nicht verfügbar.
- **Interaktiver Schritt**: jeder frische Login braucht einen Menschen (Device-Code). Nach einem
  Volume-Verlust (siehe Backup-TODO) also wieder Schritt 3.

**Zurück zu `openai-api` (Platform-Key, Pay-per-Token):** im HelmRelease `config.model.provider: openai-api`,
`default` z. B. `gpt-4o-mini`, `auth.deviceFlow.enabled: false`, `readyNotify.enabled: false`; in
`hermes-secrets` `OPENAI_API_KEY=sk-…` eintragen; in `networkPolicy.yaml` `api.openai.com` statt
`auth.openai.com`/`chatgpt.com` freigeben. Auf einem bestehenden Volume zusätzlich einmalig
`bootstrap.overwrite: true`, damit `config.yaml` neu geschrieben wird.

### ⚠️ TODO: Backup der Hermes-PVC

Die PVC `hermes` (Longhorn, 10Gi) ist die **einzige Kopie** von Memory, Skills, Sessions, `config.yaml`, der
OAuth-Tokens (`auth.json` Codex, `google_token.json`, `mcp-tokens/` Todoist und GitLab) und der nachinstallierten Python-Extras.
Zwei Longhorn-Replikate schützen vor Node-Ausfall, nicht vor Löschen oder kaputtem Volume. Noch offen:

1. Longhorn-Backup-Target auf karibik einrichten (S3 → DigitalOcean Space `hopps`, eigener Prefix
   `karibik-longhorn`; Credentials als Secret im Namespace `longhorn-system`, Werte in
   `defaultSettings.backupTarget`/`backupTargetCredentialSecret` des Longhorn-Overlays).
2. `RecurringJob` (z. B. täglich, Retention 14) mit Gruppe `default` oder Label-Selektor; PVC `hermes`
   per `recurring-job-group.longhorn.io/default: enabled` annotieren.
3. Restore-Test dokumentieren (Volume aus Backup → PVC → Pod neu starten).

Bis dahin gilt: Änderungen an `SOUL.md`/Skills sind nur auf dem Volume. Behelf:
`kubectl -n hermes exec deploy/hermes -c hermes-agent -- tar czf - /opt/data > hermes-data.tgz`.

### Stolpersteine

- **Helm wartet nicht auf den Menschen** (`install.disableWait: true`): Beim ersten Rollout am 2026-11-08 hat
  helm-controller nach 10 Minuten `ProgressDeadlineExceeded` des Deployments als „stalled“ gewertet, den Install
  abgebrochen und deinstalliert – der laufende Device-Login war damit weg. Deshalb wartet der Install nicht mehr
  (das HelmRelease ist `Ready`, bevor der Pod läuft; Pod-Status per `kubectl` prüfen), ein `postRenderers`-Patch
  setzt `progressDeadlineSeconds: 3600`, und die PVC trägt `helm.sh/resource-policy: keep`, damit kein
  Uninstall das Volume mitnimmt. Upgrades warten weiterhin, der Token liegt dann schon auf dem Volume.
- **Dashboard-Chat hängt in „queued“ / „retrying in 30s“, Telegram geht aber** (2026-11-08): Die TUI öffnet
  den Control-Socket `gateway.sock` nur, wenn `HERMES_HOME` dem Hermes-User (UID 10000) gehört
  (`unsafe_control_path`, `hermes_cli/gateway_runtime_discovery.py`). Die Wurzel eines Longhorn-Volumes gehört
  root, `fsGroup` setzt nur die Gruppe, chown ist unter PSS `restricted` unmöglich. Lösung im HelmRelease per
  `postRenderers`: `/opt/data` ist das Unterverzeichnis `home` des Volumes (`subPath`), ein vorgeschalteter
  Init-Container `prepare-home` (busybox, UID 10000) legt es an. Diagnose: `hermes chat -q test` im Pod zeigt
  den Fehler im Klartext; `/opt/data/logs/tui_gateway_crash.log` zeigt die Reconnect-Schleife. Die alten
  Dateien aus der Volume-Wurzel (erster Start) liegen noch dort, nur `auth.json` wurde nach `home/` kopiert.
- **Dashboard-Terminal hängt in „queued“ / „retrying in 30s“, Pod läuft seit Tagen** (2026-11-18): Variante
  des vorigen Falls mit anderem Grund: `gateway.sock` hatte Modus `0660` statt `0600`, der TUI-Bootstrap
  (`ui-tui/dist/scripts/gateway_bootstrap.py`) meldet `unsafe_control_permissions` und die TUI probiert es
  endlos alle 30 s. Verursacher war der fsGroup-Durchlauf des Kubelet (`fsGroupChangePolicy` Default
  `Always`): er setzt bei jedem Mount rekursiv `g+rw` auf alle Dateien, hier am 2026-11-13 05:50 UTC ohne
  Pod-Neustart (Kubelet-Neustart auf barbossa-kube), erkennbar an identischer ctime aller Dateien unter
  `/opt/data`. Sofort-Hilfe: `kubectl -n hermes exec deploy/hermes -c hermes-agent -- chmod 600
  /opt/data/gateway.sock`, die offene TUI verbindet beim nächsten Versuch. Dauerhaft: `fsGroupChangePolicy:
  OnRootMismatch` im `podSecurityContext` des HelmRelease (das Chart reicht den Wert durch). Diagnose
  reproduzierbar im Pod: `cd /opt/hermes && PYTHONPATH=/opt/hermes HERMES_PYTHON_SRC_ROOT=/opt/hermes
  /opt/hermes/.venv/bin/python ui-tui/dist/scripts/gateway_bootstrap.py --start` zeigt den Grund im Klartext.
- **Image 2,2 GB**: erster Pull dauert, dazu der Skills-Sync beim ersten Start. HelmRelease- und
  Kustomization-Timeout stehen deshalb auf 15 Minuten.
- **Dashboard „fails closed“**: fehlen die `HERMES_DASHBOARD_BASIC_AUTH_*`-Variablen, startet der
  Dashboard-Dienst nicht und der Ingress antwortet 502/503. Die Readiness-Probe (TCP 9119) bleibt rot.
- **config.yaml wird nur einmal geseedet** (`bootstrap.overwrite: false`): Änderungen an
  `dashboard.publicUrl`, `trustedProxies` oder dem Modell im HelmRelease greifen auf einem bestehenden
  Volume erst mit einmaligem `bootstrap.overwrite: true` (oder per Dashboard/`/model` zur Laufzeit).
- **Chart-Version ≠ Upstream-Version**: Chart 1.23.0 pinnt `v0.22.5`; Renovate liefert die Bumps.
- **Pod hängt in `Init:1/2`**: der Codex-Login wartet auf deine Bestätigung (Schritt 3). Kommt kein Telegram,
  Code aus `kubectl -n hermes logs deploy/hermes -c auth-device-login` nehmen; Ursache meist fehlendes `/start`
  an den Bot oder falsche `TELEGRAM_HOME_CHANNEL`. Egress-Drops gegen `auth.openai.com` per Hubble prüfen.
- **Namen**: Deployment, Service, ServiceAccount und PVC heißen alle `hermes` (`fullnameOverride`),
  die Container heißen `seed-config`, `auth-device-login` (Init) und `hermes-agent`, das SOPS-Secret
  `hermes-secrets`, das Chart-Secret `hermes-env`.

## 4f. Renovate (self-hosted) – Abhängigkeits-Updates für GitHub und GitLab

Renovate läuft als **CronJob auf karibik** und ersetzt die Mend-Renovate-App auf GitHub. Zwei Instanzen
aus demselben Chart, weil Renovate pro Lauf nur eine Plattform bedient:

| Instanz (HelmRelease) | Plattform | Repos | Zeitplan |
| --- | --- | --- | --- |
| `renovate-github` | github.com | `manuelhummler/flux-multicluster` | stündlich um :05 |
| `renovate-gitlab` | gitlab.com | `hummler-gbr/pro-makler` | stündlich um :35 |

### Entscheidungen (2026-11-11)

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Chart | Offizielles Chart [renovatebot/helm-charts](https://github.com/renovatebot/helm-charts) `46.422.2` als OCI (`oci://ghcr.io/renovatebot/charts`), Image `ghcr.io/renovatebot/renovate` = `appVersion` (`44.227.4`) | Upstream-Chart, schlank (CronJob + ConfigMap). Renovate bumpt sich selbst; weil das Chart mehrmals täglich erscheint, begrenzt eine `packageRule` in `renovate.json` die Bumps auf Montag früh. |
| Betriebsmodell | CronJob, **kein** Webhook/Ingress | Kein öffentlicher Endpunkt nötig. Nachteil: Reaktion auf Checkboxen im Dependency-Dashboard/MR erst beim nächsten Lauf (≤ 1 h). |
| Repos | **feste Liste** (`repositories`), kein `autodiscover` | Nichts passiert ungeplant, auch wenn das Token mehr Repos sehen kann. Neues Repo = Eintrag im HelmRelease. |
| Konfiguration | Global (Admin) im HelmRelease als `config.js`, Repo-Regeln bleiben im jeweiligen Repo (`renovate.json`) | `config.js` liest Tokens aus Umgebungsvariablen – nichts Geheimes in der ConfigMap. `requireConfig: required` + `onboarding: true`: ohne Repo-Config gibt es nur einen Onboarding-PR/-MR. |
| Secrets | Je Instanz eine SOPS-Datei im Overlay → Secret → `envFrom` | Muster wie hermes. Kein Registry-Token nötig (keine privaten Images im Repo). |
| Commits (GitHub) | `platformCommit: enabled` | Commits über die API, von GitHub als „Verified“ signiert, Autor ist der Token-Besitzer. |
| Egress | Entity `world` auf TCP 443, sonst default-deny | Renovate fragt jede Registry, jedes Helm-Repo und jede Paketquelle der Repos ab und lädt Tools nach – eine FQDN-Allowlist würde bei jeder neuen Abhängigkeit still brechen. `world` schließt kube-apiserver und Cluster-Pods aus. |
| Pod Security | Namespace `renovate` mit PSS `restricted`, UID 12021 (User des Images), kein SA-Token (postRenderer) | Root-FS bleibt beschreibbar: containerbase installiert node/helm/… zur Laufzeit. |
| Cache | keiner (kein PVC) | Jeder Lauf klont frisch; bei zwei kleinen Repos unkritisch. Bei Bedarf `renovate.persistence.cache` (Longhorn). |

### Aufbau

| Datei | Inhalt |
| --- | --- |
| [base/helm-repository/renovate.yaml](../../infrastructure/base/helm-repository/renovate.yaml) | OCI-HelmRepository (landet per Kustomize-`namespace` im Namespace `renovate`) |
| [base/apps/renovate/](../../infrastructure/base/apps/renovate/) | Namespace (PSS restricted), HelmReleases `renovate-github`/`renovate-gitlab`, CiliumNetworkPolicy, default-deny |
| [karibik/renovate/](../../infrastructure/karibik/renovate/) | Overlay + Secrets `renovate-github-env`/`renovate-gitlab-env` aus `*-encrypted.env` (SOPS); Vorlagen `*.env.example` |
| [clusters/karibik/infrastructure.yaml](../../clusters/karibik/infrastructure.yaml) | Kustomization `renovate` (keine Abhängigkeiten, Healthchecks auf beide HelmReleases) |
| [renovate.json](../../renovate.json) | neue `packageRule`: Bumps des Renovate-Charts nur montags vor 6 Uhr |

### Schritt 1 – Tokens anlegen

**GitHub** (`RENOVATE_TOKEN` der Instanz `renovate-github`): eigener **Bot-Account**, PRs und Commits
erscheinen unter diesem Account statt unter `manuelhummler`.

1. Mit deinem Account: `flux-multicluster` → Settings → Collaborators → Bot einladen, Rolle **Write**.
   Einladung mit dem Bot-Account annehmen (E-Mail oder github.com/notifications).
2. Mit dem Bot-Account: Settings → Developer settings → Personal access tokens → **Tokens (classic)** →
   Scopes **`repo`** und **`workflow`**, Ablaufdatum setzen und notieren.

Warum classic: Ein fine-grained PAT kann nur Repos seines eigenen Owners (User oder Organisation) auswählen.
Als Collaborator auf einem fremden **persönlichen** Repo taucht `flux-multicluster` dort nicht auf. Der classic
PAT gilt zwar für alle Repos des Bots, der hat aber nur dieses eine. `workflow` ist nötig, weil Renovate
`.github/workflows/` (MegaLinter-Action) aktualisiert, sonst lehnt GitHub den Push ab.
Lege das Repo später in eine Organisation, geht auch ein fine-grained PAT des Bots (Contents, Pull requests,
Issues, Workflows: Read and write; Commit statuses, Checks: Read).

**Kein GHCR-Token** (Entscheidung 2026-11-18): Die Mend-App hatte einen Lese-Zugang (Account `blackwolfk-9`)
für das private Image `ghcr.io/open-project-e-v/fest-der-demokratie`. Die App ist samt Registry-Regel und
Automerge-Regel aus dem Repo entfernt (siehe Phase 3), es gibt keine privaten Images mehr.

**GitLab** (`RENOVATE_TOKEN` der Instanz `renovate-gitlab`): Personal Access Token mit `api`, `read_user`,
`write_repository` eines Users, der in `hummler-gbr/pro-makler` mindestens *Developer* ist (Project/Group
Access Tokens gibt es auf gitlab.com nur in bezahlten Tiers). Ablaufdatum notieren – GitLab-PATs laufen
spätestens nach einem Jahr ab.

**GitHub lesend** (`GITHUB_COM_TOKEN` der GitLab-Instanz): Fine-grained PAT ohne Repo-Zugriff
(„Public repositories (read-only)“). Ohne Token gilt das anonyme Limit von 60 Requests/Stunde für Changelogs
und `github-releases`-Lookups; Feld leer lassen geht trotzdem.

### Schritt 2 – Secrets befüllen (vor dem Push)

Die verschlüsselten Dateien enthalten Platzhalter (`REPLACE_ME`):

```bash
sops infrastructure/karibik/renovate/renovate-github-env-encrypted.env
```

```bash
sops infrastructure/karibik/renovate/renovate-gitlab-env-encrypted.env
```

### Schritt 3 – Mend-App für flux-multicluster abschalten (vor dem ersten Lauf)

Sonst arbeiten zwei Renovates am selben Repo. GitHub → Settings → Applications → *Renovate* → Configure →
`flux-multicluster` aus der Repo-Auswahl entfernen (oder App deinstallieren).

Offene PRs und das Dependency-Dashboard-Issue der App gehören `renovate[bot]`. Der neue Renovate findet die
Branches gleichen Namens, sieht aber einen fremden Autor und fasst sie als „manuell bearbeitet“ nicht mehr an.
Daher: offene Renovate-PRs schließen (Branches löschen) und das alte Dashboard-Issue schließen – der erste Lauf
legt beides neu an.

**Erledigt am 2026-11-19:** Weil die App beim ersten Lauf des Bots noch aktiv war, liefen beide einen Tag
parallel. Danach App entfernt, alle offenen PRs von `app/renovate` samt Branches geschlossen, dazu verwaiste
`renovate/*`-Branches ohne PR (letzter Commit `renovate[bot]`) gelöscht und das alte Dashboard (#2) geschlossen.
Das Dashboard des Bots ist #158.

### Schritt 4 – Rollout und erster Lauf

```bash
flux reconcile kustomization renovate --with-source
```

```bash
kubectl -n renovate get helmrelease,cronjob
```

Ersten Lauf nicht abwarten, sondern sofort aus dem CronJob starten und die Logs ansehen:

```bash
kubectl -n renovate create job --from=cronjob/renovate-github renovate-github-manual
```

```bash
kubectl -n renovate logs -f job/renovate-github-manual
```

Danach dasselbe mit `renovate-gitlab`. Erwartet: GitHub → neue PRs/Dashboard-Issue unter dem Token-Account;
GitLab → Onboarding-MR „Configure Renovate“ in `pro-makler` (enthält eine `renovate.json`, nach dem Merge
kommen die eigentlichen Update-MRs). Die manuellen Jobs danach löschen
(`kubectl -n renovate delete job renovate-github-manual`).

### Weiteres Repo hinzufügen

Repo in `repositories` des passenden HelmReleases ergänzen und dem Token Zugriff geben (fine-grained PAT:
Repository access erweitern). Ein Repo ohne Renovate-Config bekommt zuerst einen Onboarding-PR.

### Stolpersteine

- **Private Registry in pro-makler**: Nutzt das Repo eigene Images aus `registry.gitlab.com`, braucht Renovate
  dafür eine `hostRule` (z. B. in der `renovate.json` von pro-makler mit `{{ secrets.… }}` plus Eintrag unter
  `secrets` in der globalen Config der GitLab-Instanz). Symptom sonst: „Failed to look up docker package“.
- **Lookup-Fehler wegen Egress**: Nur 443 ist offen. Ein Helm-Repo über reines HTTP oder ein Git-Zugriff
  per SSH (Port 22) schlägt fehl – in Hubble als Drop im Namespace `renovate` sichtbar.
- **Token abgelaufen**: Job endet mit `Authentication failure` bzw. `401`; neuen Token per `sops` eintragen,
  pushen, Lauf manuell starten.
- **Job läuft länger als 50 Minuten**: `activeDeadlineSeconds: 3000` bricht ab, `concurrencyPolicy: Forbid`
  verhindert parallele Läufe derselben Instanz.

## 4g. Hindsight – Langzeit-Memory für Hermes (eingerichtet 2026-11-18)

[Hindsight](https://github.com/vectorize-io/hindsight) (Vectorize, MIT) ist ein Memory-System für Agenten:
`retain` zieht mit einem LLM Fakten, Entitäten und Zeitbezüge aus jedem Gesprächs-Turn, `recall` sucht
parallel über Vektoren, Stichwörter (BM25), Entitäts-Graph und Zeit und rerankt die Treffer, `reflect`
beantwortet Fragen mit Zitaten aus dem Gedächtnis. Hermes bindet es als **Memory-Provider-Plugin** an
(Auto-Recall vor jedem Turn, Auto-Retain danach, dazu die Tools `hindsight_recall`, `hindsight_retain`,
`hindsight_reflect`). Das eingebaute Hermes-Memory (`MEMORY.md`/`USER.md`) bleibt zusätzlich aktiv.
Die **Control-Plane-UI** unter `https://hindsight.hummler.com` zeigt Banks, Fakten und Entitäten und
erlaubt Testabfragen. Alles läuft im Cluster, nichts geht an Vectorize.

Vorher kurz ausprobiert und wieder verworfen: **Honcho** (Plugin am 2026-11-18 installiert, nie konfiguriert,
gleichentags entfernt). Honcho modelliert eine Person (Repräsentation, dialektisches Nachfragen) statt
Fakten und braucht entweder Honcho Cloud (Daten bei Plastic Labs) oder self-hosted einen bezahlten
OpenAI-API-Key für den Deriver; Hindsight kann das Abo per „Sign in with ChatGPT“ nutzen und bringt eine
offene UI mit.

### Entscheidungen (2026-11-18)

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Betrieb | **Self-hosted** im Namespace `hindsight`: offizielles Chart `oci://ghcr.io/vectorize-io/charts/hindsight` `1.2.1` (Images `ghcr.io/vectorize-io/hindsight-api` und `-control-plane`, Tag = appVersion), Modus `local_external` im Hermes-Plugin | Hindsight Cloud wäre bequemer (Dashboard, Credits), aber jeder Hermes-Turn und jeder Memory-Eintrag ginge an Vectorize. Kein eingebetteter Daemon im Hermes-Pod (`local_embedded` bräuchte dort Torch, Postgres und 2 GB RAM extra). |
| Datenbank | Rolle + Database `hindsight` im **CNPG-Cluster** (Phase 1), pgvector 0.8 ist im CNPG-Image; Chart-Postgres (`ankane/pgvector`) aus | Backup und Failover kommen gratis mit (Barman nach DigitalOcean). Haken: `vector` ist nicht „trusted“ – die Extension muss einmalig als Superuser angelegt werden, die `Database`-CRD des Operators 1.25 kennt `spec.extensions` noch nicht (ab 1.26). |
| LLM für retain/reflect | Provider `chatgpt` („Sign in with ChatGPT“, OAuth-Token des ChatGPT-Abos gegen `api.openai.com/v1/responses`), Modell `gpt-6-luna`, `HINDSIGHT_API_LLM_REASONING_EFFORT=low` | Kein API-Key (das Abo hat keinen API-Zugang). Vorbehalt wie bei Hermes (4e „Vorbehalte Codex-OAuth“): laut OpenAI „nur für persönliche Entwicklungsnutzung“, Preview, und das 5-Stunden-Limit teilt sich Hindsight mit Hermes/Codex. Ist es erschöpft, verschiebt Hindsight retain um 30 min (kein Datenverlust). `openai-codex` (dieselbe `auth.json` wie Hermes) **nicht** – zwei Prozesse auf einem Refresh-Token ergeben `refresh_token_reused`. |
| Embeddings / Reranker | lokal auf CPU, **mehrsprachig**: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384 dim) und `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | Die Chart-Defaults (`BAAI/bge-small-en-v1.5`, `hindsight-ai/hs-rerank-1`) sind englisch bzw. „acht Sprachen“ ohne Nennung von Deutsch. Die gewählten sind Hindsights eigenes Mehrsprachen-Beispiel (`docker/docker-compose/custom-models`). Download beim ersten Start von Hugging Face auf ein Cache-Volume. **Embedder später wechseln = `hindsight-admin reembed`** (Dimension allein reicht nicht). |
| Zugriff auf die Daten-API | Für Hermes und die eigene Control Plane **nur im Cluster**: Cilium lässt an Port 8888 den Hermes-Pod, die Control Planes und (seit 2026-12-15) Traefik – gedacht nur für Hopplers Route, technisch aber für jede Traefik-Route (siehe „Hoppler von außen“); **zusätzlich Bearer-Key** pro Benutzer (siehe „Mehrere Benutzer“), den Hermes (`HINDSIGHT_API_KEY`) und die Control Plane (`HINDSIGHT_CP_DATAPLANE_API_KEY`) mitschicken. Auf `hindsight.hummler.com` kein Ingress auf `/v1` | Die API hat von Haus aus keine Authentifizierung – wer sie erreicht, liest und löscht das ganze Gedächtnis. Zwei unabhängige Hürden statt einer Netzwerkregel. |
| Mehrere Benutzer (2026-12-15) | `StaticKeysTenantExtension` statt `ApiKeyTenantExtension`: `HINDSIGHT_API_TENANT_USERS=manuel:<Key>,hoppler:<Key>`, jeder Key führt in ein eigenes Postgres-Schema `user_<name>`. Die Extension (zwei Python-Dateien, Tag `v1.2.1`) liegt im Repo und hängt als ConfigMap unter `/app/extensions` im API-Pod (`PYTHONPATH`) | Eine Bank ist nur ein Namensraum, keine Zugriffsgrenze; getrennt wird über das Schema. Die Extension ist nicht im Image und nicht auf PyPI, ein eigenes 9-GB-Image wäre unverhältnismäßig. Verworfen: zweite Instanz (2 GB RAM, zweites Release; wäre nötig für einen eigenen LLM-Zugang), nur eigene Bank mit gleichem Key (keine Grenze). `public` ist seitdem über keinen Key mehr erreichbar. |
| Hoppler von außen (2026-12-15) | Eigener Host `hindsight-hoppler.hummler.com`: `/` → zweite Control Plane mit Hopplers Key und eigenem Access-Key; `/v1` und `/mcp` → Daten-API über eine Traefik-`IngressRoute`, die nur Anfragen mit `Authorization: Bearer <Hopplers Key>` durchlässt und den Header per Middleware fest auf Hopplers Key setzt; alles andere bekommt `418` (`noop@internal`) | Hoppler arbeitet außerhalb des Clusters. Über diese Route sieht die API ausschließlich Hopplers Key: Traefik prüft nur, ob einer der `Authorization`-Header passt, die API liest den ersten – deshalb überschreibt die Middleware `hindsight-hoppler-force-key` den Header. Ein Fehler in der Route führt zu „nichts kommt durch“. **Restrisiko:** Die Cilium-Regel `allow-ingress-to-api-from-traefik` öffnet Port 8888 für jede Traefik-Route, nicht nur für diese. Der Key von `manuel` (Hermes) bleibt von außen nur so lange unbrauchbar, wie kein anderes Traefik-Objekt im Cluster auf `hindsight-api` zeigt (`allowCrossNamespace` ist an; die Preview-ServiceAccounts `beg-<id>-app` dürfen Middlewares anlegen). Wer solche Objekte anlegen kann und zusätzlich den Key von `manuel` hat, käme von außen an dessen Schema. Weiterer Preis: Hopplers Key steht im Klartext in `IngressRoute` und `Middleware` im Cluster (nicht in Git) und ist damit auch über etcd und die Traefik-API/das Dashboard lesbar; der Vergleich in Traefik läuft nicht in konstanter Zeit – die API prüft den Key danach noch einmal. Verworfen: zweiter API-Pod nur mit Hopplers Key (2 GB RAM; wäre die Variante ohne das Restrisiko), Marker-Header plus eigene Unterklasse der Extension (eigener Code, offen wenn der Marker fehlt). retain/reflect von Hoppler laufen über dasselbe ChatGPT-Abo (geteiltes 5-Stunden-Limit). |
| UI-Login | `HINDSIGHT_CP_ACCESS_KEY` (Zufallswert in SOPS), Ingress Traefik + Let's Encrypt nur für die Control Plane | oauth2-proxy gibt es auf karibik (noch) nicht; nach dem Keycloak-Cutover kann ein ForwardAuth davor (die UI selbst kennt kein OIDC). |
| Storage | PVC `hindsight-api-model-cache` 5Gi, StorageClass `longhorn-cache` (1 Replik, keine Backup-Gruppe, kommt aus dem Hermes-Overlay), `helm.sh/resource-policy: keep`; trägt `/home/hindsight/.cache` (Modelle) und per subPath `/home/hindsight/.hindsight` (ChatGPT-Credentials) | Modelle sind reproduzierbar, der ChatGPT-Login in Minuten wiederholt – kein Backup nötig, aber `keep`, damit ein Helm-Uninstall den Login nicht mitnimmt. Die Memory-Daten selbst liegen in Postgres (gesichert). |
| Pod Security | Namespace `restricted`; Chart-Werte (non-root UID 1000, drop ALL, kein Privilege-Escalation) plus `seccompProfile: RuntimeDefault`; Rootfs beschreibbar; API ohne SA-Token | Beide Images schreiben Caches ins Rootfs (Next.js, Python). |
| Egress (API) | `postgres-cluster` (5432), Hugging Face (`huggingface.co`, `*.huggingface.co`, `hf.co`, `*.hf.co` bis drei Labels), OpenAI (`api.openai.com`, `auth.openai.com`, `chatgpt.com`), alle 443; Control Plane nur → API | Wie bei Hermes: eine Policy pro Ziel, Rezept 4e „Egress erweitern“. |
| Hermes-Seite | Init-Container `install-extras`: `hermes plugins install hindsight --enable --yes-deps` (nur wenn fehlend), schreibt `/opt/data/hindsight/config.json` (0600) bei jedem Start, entfernt ein etwaiges Honcho-Plugin; HelmRelease `config.memory.provider: hindsight`, `config.plugins.enabled: [hindsight]`, Secret `hermes-hindsight` als `HINDSIGHT_API_KEY` | Git bleibt die Wahrheit (config.yaml wird bei jedem Start neu geschrieben). Plugin-Updates bewusst von Hand (`hermes plugins update hindsight`), damit nicht jeder Pod-Start den Stand wechselt. Hermes hängt **nicht** per `dependsOn` an Hindsight: ist die API weg, puffert das Plugin retain und liefert keinen Recall – Hermes antwortet trotzdem. |
| Eine Bank | `bank_id: hermes` für alle Kanäle (Telegram, Dashboard, Cron) | Ein Nutzer, ein Gedächtnis (seit 2026-12-15 im Schema `user_manuel`). Mehrere Banks (z. B. pro Projekt) gingen über `bank_id_template` oder `.hindsight/config.toml` in vertrauten Repos. |

### Aufbau

| Datei | Inhalt |
| --- | --- |
| [base/helm-repository/hindsight.yaml](../../infrastructure/base/helm-repository/hindsight.yaml) | OCI-HelmRepository (per Kustomize-`namespace` im Namespace `hindsight`) |
| [base/apps/hindsight/](../../infrastructure/base/apps/hindsight/) | Namespace (PSS restricted), HelmRelease (`valuesFrom` für Passwort, Benutzerliste, Control-Plane-Key, UI-Key), CiliumNetworkPolicies, default-deny + allow-acme, `extensions/` mit der `StaticKeysTenantExtension` (ConfigMap `hindsight-extensions`) |
| [karibik/hindsight/](../../infrastructure/karibik/hindsight/) | Overlay + Secrets `hindsight-db` (CNPG-Datei), `hindsight-api-key` (Key von `manuel`), `hindsight-cp`, `hindsight-tenants` (Benutzerliste, Secret-Manifest mit Values-Block), `hindsight-hoppler` (SOPS); `patch-hoppler-control-plane.yaml` (zweite Control Plane über `extraObjects`), `hoppler.yaml` (Ingress, IngressRoute, Cilium-Regel Traefik → API) |
| [karibik/cloudnative-pg-cluster/](../../infrastructure/karibik/cloudnative-pg-cluster/) | Rolle `hindsight` (cluster.yaml), Database `hindsight` (database.yaml), Secret aus `secrets/hindsight-encrypted.env` |
| [base/apps/hermes/helm-release.yaml](../../infrastructure/base/apps/hermes/helm-release.yaml) | `config.memory.provider`, `config.plugins.enabled`, `extraEnvFrom` `hermes-hindsight`, Plugin-Block in `install-extras` |
| [base/apps/hermes/networkPolicy.yaml](../../infrastructure/base/apps/hermes/networkPolicy.yaml) | `allow-egress-to-hindsight` (Namespace `hindsight`, Label `app.kubernetes.io/component: api`, 8888) |
| [karibik/hermes/kustomization.yaml](../../infrastructure/karibik/hermes/kustomization.yaml) | Secret `hermes-hindsight` aus `../hindsight/hindsight-api-key-encrypted.env` |
| `configs/secret-encrypted.env` | `HINDSIGHT_DOMAIN=hindsight.hummler.com`, `HINDSIGHT_HOPPLER_DOMAIN=hindsight-hoppler.hummler.com`, `HINDSIGHT_HOPPLER_API_KEY` (für die Traefik-Regel) |
| [clusters/karibik/infrastructure.yaml](../../clusters/karibik/infrastructure.yaml) | Kustomization `hindsight` (dependsOn longhorn, traefik, cluster-issuer, cloudnative-pg-cluster, hermes; Timeout 20m wegen 9-GB-Image) |

Die drei Zufallswerte (DB-Passwort, API-Key, UI-Key) wurden beim Einrichten erzeugt und mit dem
Cluster-Recipient verschlüsselt; nachsehen mit `sops -d <datei>`.

### Schritt 1 – cluster-secrets (erledigt 2026-11-18)

`HINDSIGHT_DOMAIN=hindsight.hummler.com` steht bereits in `configs/secret-encrypted.env` (per `sops set`
ergänzt, im selben Commit). Ohne den Key schlüge die Kustomization `hindsight` mit „variable not set“ fehl
(strict substitution). DNS ist schon da (`*.hummler.com` → karibik-LB).

### Schritt 2 – Push, pgvector anlegen, Rollout prüfen

1. Push. Flux legt zuerst Rolle und Database im CNPG-Cluster an (`cloudnative-pg-cluster`), dann Namespace,
   Secrets und HelmRelease `hindsight`.
2. **Einmalig** die Extension als Superuser anlegen (der DB-Owner darf das nicht, `vector` ist nicht „trusted“):

   ```bash
   kubectl -n cnpg-cluster exec postgres-cluster-1 -c postgres -- psql -U postgres -d hindsight -c 'CREATE EXTENSION IF NOT EXISTS vector'
   ```

   Vorher ist der API-Pod in `CrashLoopBackOff` (Migration scheitert) – das ist erwartet. Sobald der CNPG-Operator
   ≥ 1.26 ist (Renovate), kann das in `database.yaml` als `spec.extensions: [{name: vector}]` stehen.
3. Prüfen:

   ```bash
   flux -n flux-system get kustomizations hindsight hermes
   kubectl -n hindsight get pods,pvc,ingress
   kubectl -n hindsight logs deploy/hindsight-api --tail=50      # erster Start: Modell-Download (Minuten), dann "Uvicorn running"
   ```

   Der API-Pod meldet erst „ready“, wenn Embedder und Reranker geladen sind (Startup-Probe bis 15 min).

### Schritt 3 – ChatGPT-Login für retain/reflect (einmalig)

Ohne Login startet die API zwar, aber jeder `retain` schlägt fehl (Log: fehlende Credentials). Der Login läuft
über OpenAIs „Sign in with ChatGPT“; die Callback-URL zeigt auf `127.0.0.1:1455`, deshalb per Port-Forward
aus dem Pod heraus:

```bash
kubectl -n hindsight port-forward deploy/hindsight-api 1455:1455        # Terminal 1, offen lassen
kubectl -n hindsight exec -it deploy/hindsight-api -- hindsight-admin chatgpt login --no-browser   # Terminal 2
```

Die gedruckte URL im Browser auf dem Laptop öffnen, mit dem ChatGPT-Konto anmelden und die **Nutzung des Abos
in Drittanbieter-Apps** erlauben (Nachfrage im Flow; später erneut mit `--enable-plan-usage`). Der Browser ruft
danach `127.0.0.1:1455` auf dem Laptop auf, der Port-Forward trägt das in den Pod, das Skript schreibt
`/home/hindsight/.hindsight/chatgpt/credentials.json` (0600, auf dem Cache-Volume). Prüfen:

```bash
kubectl -n hindsight exec deploy/hindsight-api -- hindsight-admin chatgpt status
```

Alternative ohne Port-Forward: `pip install hindsight-api` auf dem Laptop, dort `hindsight-admin chatgpt login`,
die Datei in den Pod kopieren und `hindsight-admin chatgpt login --from-file <datei>` ausführen, danach auf
dem Laptop `hindsight-admin chatgpt logout --local-only` (das Refresh-Token rotiert, zwei Kopien kollidieren).

**Danach den API-Pod neu starten** – der laufende Prozess merkt sich „keine Credentials“ vom Start und liest die
Datei nicht nach (beobachtet 2026-11-18: retain scheiterte weiter, bis `kubectl -n hindsight rollout restart
deploy/hindsight-api`). Liegengebliebene Retain-Tasks wiederholt der Worker nur wenige Male; was in dieser Zeit
gesprochen wurde, landet nicht im Gedächtnis.

Das Token erneuert sich selbst (Access-Token 1 h). Nach einem Volume-Verlust: Schritt 3 wiederholen.

### Schritt 4 – Hermes und UI prüfen

```bash
kubectl -n hermes logs deploy/hermes -c install-extras | grep -i -E "hindsight|honcho"
kubectl -n hermes exec deploy/hermes -c hermes-agent -- sh -c 'cd /opt/data && hermes memory status'   # Provider: hindsight
kubectl -n hermes exec deploy/hermes -c hermes-agent -- sh -c 'cd /opt/data && hermes plugins list | grep -A1 hindsight'
```

Dann im Chat etwas Merkbares sagen („Merk dir: …“) und nach einem `/new` danach fragen. In der UI
(`https://hindsight.hummler.com`, Login mit dem UI-Key aus `sops -d infrastructure/karibik/hindsight/hindsight-cp-encrypted.env`)
erscheint die Bank `hermes` mit den extrahierten Fakten; dort lassen sich auch Recall-Abfragen testen.
Hermes markiert injizierte Erinnerungen im Chat mit 👁️ (`recall_indicator`).

### Betrieb

| Was | Wie |
| --- | --- |
| Chart-Update | Renovate bumpt `version` im HelmRelease; die Images hängen an der appVersion. API-Image ~9 GB: Rollout dauert. **Dabei die Extension prüfen:** die zwei Dateien unter `base/apps/hindsight/extensions/` mit dem neuen Tag im Hindsight-Repo vergleichen (`hindsight-extensions/static-keys-tenant/`), bei Änderungen übernehmen und `podAnnotations.hindsight-extensions/version` im HelmRelease mitziehen (sonst startet der Pod nicht neu). |
| Benutzer hinzufügen | Key erzeugen (`openssl rand -hex 32`, nur ASCII, kein Komma), in `hindsight-tenants-encrypted.yaml` an die Liste hängen (`sops` im Verzeichnis `infrastructure/karibik` aufrufen, dort liegt `.sops.yaml`), Push, dann in dieser Reihenfolge anstoßen: `flux reconcile ks configs --with-source`, `flux reconcile ks hindsight`, `flux reconcile hr hindsight -n hindsight` (sonst bis zu 10 min Versatz). Das Schema `user_<name>` legt der API-Pod beim Start an (Migration über alle Benutzer der Liste). Zugriff von außen und eigene UI brauchen zusätzlich die Bausteine wie bei Hoppler (`hoppler.yaml`, Patch, Secret). |
| Key rotieren | **Hoppler:** drei Stellen – `hindsight-tenants-encrypted.yaml`, `hindsight-hoppler-encrypted.env` (`HINDSIGHT_CP_DATAPLANE_API_KEY`), `configs/secret-encrypted.env` (`HINDSIGHT_HOPPLER_API_KEY`); danach die drei `flux reconcile`-Schritte wie bei „Benutzer hinzufügen“ (die Variablen aus `cluster-secrets` und die Benutzerliste kommen sonst zeitversetzt an – bis dahin `418` oder `401`, nie offen) und `kubectl -n hindsight rollout restart deploy/hindsight-hoppler-control-plane`. **Manuel:** zwei Stellen – `hindsight-api-key-encrypted.env` und `hindsight-tenants-encrypted.yaml`; danach Hermes und den Proxy `hindsight-mcp-auth` (claude.ai) neu starten und den Key in Claude Code (`~/.claude.json`) ersetzen. Der API-Pod startet über die Checksumme des Chart-Secrets von selbst neu. |
| Plugin-Update | `kubectl -n hermes exec deploy/hermes -c hermes-agent -- sh -c 'cd /opt/data && hermes plugins update hindsight'`, dann Pod-Neustart. Der Init-Container installiert nur, wenn das Verzeichnis fehlt. |
| Embedder wechseln | Env im HelmRelease ändern, Rollout, dann `kubectl -n hindsight exec deploy/hindsight-api -- hindsight-admin reembed`. Ohne reembed startet der Server bei anderer Dimension nicht. |
| Bank exportieren | `hindsight-admin export-bank` / `import-bank` im API-Pod (Migration, zweite Instanz). |
| Memory zurücksetzen | Bank in der UI löschen; die Hermes-Dateien `MEMORY.md`/`USER.md` sind davon unabhängig (`hermes memory reset`). |
| Keycloak-Cutover | Traefik-ForwardAuth vor den Ingress, `HINDSIGHT_CP_ACCESS_KEY` kann dann bleiben (zweiter Faktor) oder entfallen. |

### Stolpersteine

- **`401` in der UI oder im Hermes-Log** → API-Key-Mismatch: `hindsight-api-key` (Namespace `hindsight`) und
  `hermes-hindsight` (Namespace `hermes`) kommen aus derselben SOPS-Datei; nach einer Änderung beide Pods neu starten.
- **`refresh_token_reused`** im API-Log → die ChatGPT-Credentials wurden an zweiter Stelle benutzt (Laptop-Login
  nicht mit `logout --local-only` beendet). Schritt 3 wiederholen.
- **retain bleibt liegen** („deferred“, Retry in 30 min) → 5-Stunden-Limit des Abos erreicht, Hermes und Hindsight
  teilen es. `HINDSIGHT_API_LLM_REASONING_EFFORT=low` ist schon gesetzt; notfalls `auto_retain` im Plugin über
  `retain_every_n_turns` drosseln.
- **API startet nicht, „model init timeout“** → Hugging-Face-Download langsam; `HINDSIGHT_API_MODEL_INIT_TIMEOUT`
  (900 s) erhöhen oder Egress prüfen (`hubble observe -n hindsight --verdict DROPPED`).
- **Pod `Pending`, PVC `WaitForFirstConsumer`** → normal bis zum Scheduling; `longhorn-cache` hat 1 Replik, der
  Pod ist an den Node des Volumes gebunden.
- **Hermes: „Hindsight API … unreachable“** → Egress-Policy oder Service-Name; Test aus dem Hermes-Pod:
  `curl -s -o /dev/null -w '%{http_code}' http://hindsight-api.hindsight.svc.cluster.local:8888/health`.

- **Von außen `418`** (`hindsight-hoppler.hummler.com/v1/…`) → der `Authorization`-Header stimmt nicht exakt mit
  `Bearer <Hopplers Key>` überein (falscher Key, Key von `manuel`, kein Header). Gewollt: die Anfrage erreicht die
  API nicht. Direkt nach einer Key-Rotation: `cluster-secrets` ist schon neu, die Route noch nicht (`flux reconcile`).
- **Bank ist leer oder fehlt, obwohl sie in Postgres steht** → falsches Schema: jeder Key sieht nur `user_<name>`.
  Was noch in `public` liegt, ist über keinen Key mehr erreichbar (`hindsight-admin export-bank --schema public`).
- **Suche langsam** (Log `[RECALL HTTP] … handler_total`, Zeile `Reranking [cross-encoder]`) → fast die ganze Zeit
  braucht der Reranker auf der CPU. Seit 2026-12-16 sortiert er die Texte nach Länge und bewertet sie in 8er-Gruppen
  (`HINDSIGHT_API_RERANKER_LOCAL_BUCKET_BATCHING`, `…_BATCH_SIZE`): 3,0 statt 5,9 s bei 191 Texten, 4,2 statt 8,3 s bei
  243, Bewertungen identisch. `HINDSIGHT_API_RERANKER_MAX_CANDIDATES` nicht senken: bei 100 statt bis zu 300 fehlen im
  Schnitt 3 der 10 besten Treffer. Steht der Node unter Last (GitLab-Jobs), dauert es ein Mehrfaches. Mehr
  CPU-Reservierung (heute 500m) würde helfen, nimmt aber den CI-Jobs auf `barbossa` Platz weg. Hermes durchsucht automatisch nur Beobachtungen, eine Suche über alles dauert länger.
- **API startet nicht, `ModuleNotFoundError: hindsight_ext_static_keys_tenant`** → ConfigMap `hindsight-extensions`
  fehlt oder `PYTHONPATH`/Mount im HelmRelease stimmen nicht. **`ValueError` der Extension** beim Start → Liste
  falsch geformt; die Meldung nennt den Index des Eintrags, nie den Key.
- **HelmRelease scheitert mit `key "…" has no value`** → die Benutzerliste wurde über `valuesFrom` mit `targetPath`
  eingebunden; Flux trennt dort am Komma (Helm-`--set`-Syntax). Deshalb ist `hindsight-tenants` ein Values-Block.
- **`hindsight-api-key-encrypted.env` endet mit einem Wagenrücklauf (`\r`)**: Kustomize schneidet ihn ab (im Cluster
  43 Zeichen), `sops -d | sed` nicht. Beim Kopieren des Keys in die Benutzerliste `tr -d '\r'` anhängen, sonst `401`.

### Mehrere Benutzer – eigenes Schema pro Key (eingerichtet 2026-12-15)

Entwurf und Plan: [Entwurf](../superpowers/specs/2026-12-11-hindsight-hoppler-tenant-design.md),
[Plan](../superpowers/plans/2026-12-11-hindsight-hoppler-tenant.md).

| Benutzer | Schema | Key liegt in | Wer ihn benutzt |
| --- | --- | --- | --- |
| `manuel` | `user_manuel` | `hindsight-api-key-encrypted.env`, `hindsight-tenants-encrypted.yaml` | Hermes-Plugin, Control Plane `hindsight.hummler.com`, Claude Code (Port-Forward), claude.ai (Proxy `hindsight-mcp-auth`, Abschnitt „claude.ai im Web“) |
| `hoppler` | `user_hoppler` | `hindsight-hoppler-encrypted.env`, `hindsight-tenants-encrypted.yaml`, `configs/secret-encrypted.env` | Hoppler von außen, Control Plane `hindsight-hoppler.hummler.com` |

Zugang für Hoppler: API-Basis-URL `https://hindsight-hoppler.hummler.com` (REST unter `/v1/default/…`, MCP unter
`/mcp/<bank_id>/`), Bearer-Key aus `sops -d infrastructure/karibik/hindsight/hindsight-hoppler-encrypted.env`
(`HINDSIGHT_CP_DATAPLANE_API_KEY`); UI unter `/` mit `HINDSIGHT_CP_ACCESS_KEY` aus derselben Datei. Hoppler sieht nur
das eigene Schema, kann dort aber beliebig viele Banks anlegen – eine Einschränkung auf eine einzelne Bank kennen
weder API noch UI.

**Umzug des bestehenden Gedächtnisses (einmalig, durchgeführt am 2026-12-15):** Die Extension legt auch `manuel` in ein
eigenes Schema; die Bank `hermes` lag bis dahin in `public`. Ergebnis: 384 Fakten und Beobachtungen, 21 Dokumente,
4 Mental Models und 7 Seiten stimmen mit `public` überein. `import-bank` berechnet Entitäten und Verknüpfungen neu
(198 → 181 Entitäten, 2075 → 1779 Links) und übernimmt die Änderungshistorie der Beobachtungen nicht
(`observation_history`, 101 Zeilen, liegen nur noch in `public`). Ablauf, falls er noch einmal gebraucht wird:

```bash
# 1. Hermes anhalten, damit nichts in eine neue leere Bank schreibt (import-bank verlangt, dass die Zielbank fehlt).
#    Nur skalieren, NICHT die Flux-Kustomization hermes aussetzen: hindsight hat dependsOn hermes und wird erst
#    angewendet, wenn hermes die neue Revision angewendet hat - sonst haengt der Rollout in Schritt 3.
kubectl --context karibik -n hermes scale deploy/hermes --replicas=0
# 2. warten, bis public.async_operations nichts Offenes mehr zeigt, Faktenzahl notieren, dann exportieren
#    (Archiv auf dem Cache-Volume; ohne --include-history fehlen audit_log und llm_requests, das ist gewollt)
kubectl --context karibik -n hindsight exec deploy/hindsight-api -- sh -c 'mkdir -p /home/hindsight/.cache/migration && hindsight-admin export-bank --bank hermes --output /home/hindsight/.cache/migration/hermes-public.zip'
# 3. Aenderung ausrollen (Push), dann der Reihe nach anstossen
flux --context karibik reconcile kustomization configs --with-source
flux --context karibik reconcile kustomization hindsight
#    Der API-Pod legt beim Start die Schemas user_manuel und user_hoppler an. Wird er nicht ready (Log: Migration
#    scheitert), HIER abbrechen: Commit reverten, pushen, Hermes wieder hochskalieren - public ist unveraendert.
# 4. pruefen, dass kein Hermes-Pod laeuft und die Bank hermes in user_manuel noch nicht existiert, dann importieren
#    (Embeddings werden lokal neu berechnet, kein LLM noetig)
kubectl --context karibik -n hindsight exec deploy/hindsight-api -- hindsight-admin import-bank --archive /home/hindsight/.cache/migration/hermes-public.zip --schema user_manuel
# 5. Faktenzahl vergleichen (public.memory_units gegen user_manuel.memory_units), Hermes wieder starten
kubectl --context karibik -n hermes scale deploy/hermes --replicas=1
```

**Import abgebrochen?** `import-bank` ist nicht atomar: die Bank wird zuerst angelegt, die Daten folgen in eigenen
Transaktionen. Ein zweiter Versuch scheitert dann mit `Target bank 'hermes' already exists`. Die halbe Bank vorher
in der UI `hindsight.hummler.com` löschen (sie zeigt jetzt `user_manuel`) und den Import wiederholen.

Rückfall: Commit reverten und pushen – `ApiKeyTenantExtension` liest wieder `public`, das beim Umzug nicht verändert
wird. Das gilt ohne Verlust nur, bis Hermes wieder läuft: Was danach gemerkt wird, liegt nur in `user_manuel` und wäre
nach einem Revert für Hermes nicht mehr sichtbar (dann vorher `export-bank --schema user_manuel`). Die alten Daten
in `public` und das Archiv bleiben vorerst liegen; aufräumen erst, wenn das neue Schema eine Weile läuft.

### Claude Code am selben Gedächtnis (ausprobiert 2026-11-27, Weg „Port-Forward“)

Die API bringt einen **MCP-Server** mit (`/mcp`, standardmäßig aktiv, pro Bank `/mcp/<bank_id>/`, derselbe
Bearer-Key wie bei Hermes). Claude Code auf dem Laptop ist als HTTP-MCP-Client im **User-Scope** registriert
(`~/.claude.json`, Server `hindsight`, URL `http://localhost:8888/mcp/hermes/`, Header `Authorization: Bearer …`),
also gegen die **Bank `hermes`** – Hermes und Claude Code teilen sich das Gedächtnis. Kein Ingress, keine
Policy-Änderung: der Weg führt über `kubectl port-forward`, den Cilium (Traffic vom Kubelet) durchlässt.

```powershell
kubectl --context karibik -n hindsight port-forward svc/hindsight-api 8888:8888
```

Der Port-Forward muss laufen, solange Claude Code den Server nutzt; ohne ihn meldet `claude mcp list` den Server
als nicht erreichbar, Claude Code arbeitet aber normal weiter. Registrierung (Key aus
`infrastructure/karibik/hindsight/hindsight-api-key-encrypted.env`, einmalig):

```powershell
claude mcp add -s user --transport http hindsight http://localhost:8888/mcp/hermes/ --header "Authorization: Bearer <HINDSIGHT_API_KEY>"
```

Ergebnis 2026-11-27: Server `hindsight-mcp-server 1.2.1`, 36 Tools (`retain`, `recall`, `reflect`, Mental Models,
Directives, Memories, Documents, Pages). Ohne Key antwortet `/mcp` mit 401. Claude Code ruft die Tools nur auf
Zuruf bzw. wenn es passt – kein Auto-Recall/Auto-Retain wie beim Hermes-Plugin (das brächte der Installer
`npx @vectorize-io/hindsight-coding-agents install claude-code --server self-hosted --api-url …` über Hooks, bewusst
noch nicht eingerichtet: jedes `retain` kostet Aufrufe auf dem geteilten ChatGPT-Limit).

### claude.ai im Web – OAuth über id.hummler.com (eingerichtet 2026-12-21)

claude.ai (Web, Desktop, Mobil) erreicht dasselbe Gedächtnis (Schema `user_manuel`, Bank `hermes`) als
**Custom Connector** unter `https://hindsight.hummler.com/mcp/hermes`. Der Port-Forward-Weg geht dafür nicht: die
MCP-Aufrufe kommen von Anthropics Servern (`160.79.104.0/21`), nicht vom Laptop. claude.ai kann bei normalen Konten
keinen festen `Authorization`-Header mitschicken (nur OAuth oder gar keine Anmeldung; feste Header sind eine Beta
für einzelne Organisationen), und Hindsight self-hosted spricht selbst kein OAuth (das gibt es nur in Hindsight Cloud).

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Anmeldung | OAuth über Keycloak `id.hummler.com`, Realm `hummler`, Client `claude-hindsight` (vertraulich, PKCE, Rückweg `https://claude.ai/api/mcp/auth_callback`, Mapper `aud=claude-hindsight` und `groups`), Gruppe `hindsight-mcp` (Mitglied `hummli`) – alles Crossplane in `keycloak-id-config` | Die Vorgabe aus „Claude Code am selben Gedächtnis“: ein öffentlicher `/mcp`-Pfad nur mit OAuth. Client-ID und Secret werden im Connector eingetragen, kein Dynamic Client Registration (sonst legte jede Verbindung einen neuen Client im Realm an). |
| Prüfung des Tokens | Proxy **`hindsight-mcp-auth`** (oauth2-proxy `v7.15.6` als eigenes Deployment im Namespace `hindsight`, kein Chart, keine Sessions/Redis): `--skip-jwt-bearer-tokens` prüft Signatur, Aussteller, Ablauf, `aud=claude-hindsight` und `allowedGroups: [hindsight-mcp]`; ohne oder mit ungültigem Token `401` (`--api-route`), falsche Gruppe `403` | oauth2-proxy ist im Cluster schon bekannt (4n) und geprüft, statt eigener JWT-Prüfung in einer Hindsight-Extension. Getestet 2026-12-21 lokal gegen einen Mock-Aussteller: gültig → durch, falsches `aud`, falscher Aussteller, abgelaufen, ohne Token → `401`, falsche Gruppe → `403`, `/v1/…` und andere Banks → `404`. |
| Key zur API | Der Proxy **ersetzt** den `Authorization`-Header durch den Key von `manuel` (`injectRequestHeaders` aus dem Secret `hindsight-api-key`, Umgebungsvariable im Pod; auch ein zweiter, mitgeschickter Header kommt nicht durch) | Anders als bei Hoppler steht der Key in keiner Traefik-`Middleware` und nicht in `cluster-secrets`, sondern nur im Proxy-Pod. Der Proxy reicht nur `/mcp/hermes` und `/mcp/hermes/…` weiter. |
| Discovery | `401` trägt über die Traefik-Middleware `hindsight-mcp-challenge` `WWW-Authenticate: Bearer resource_metadata="…/.well-known/oauth-protected-resource/mcp/hermes"`; die Datei (RFC 9728, `resource` = Connector-URL, `authorization_servers` = Realm `hummler`) liefert der Proxy aus einer ConfigMap, `Content-Type` setzt die Middleware `hindsight-mcp-prm-json` | Claude liest den Autorisierungsserver nur aus diesen Metadaten. Fehlt der Header, probiert Claude genau diesen Pfad selbst. |
| Netz | IngressRoute `hindsight-mcp` auf `hindsight.hummler.com` (Priorität 200 vor dem Ingress der Control Plane), Cilium: Traefik → Proxy 4180, Proxy → API 8888, Proxy → Traefik-Pods 8443 (JWKS von `id.hummler.com`, VIP wie bei dtrack) | `/v1` bleibt auf diesem Host zu. Keine IP-Allowlist auf Anthropics Bereich: Traefik sieht die Client-IP heute nicht verlässlich, und der Bereich gilt für alle Claude-Nutzer. |
| Dauer der Anmeldung | claude.ai fordert `offline_access` an, weil Keycloak es anbietet; damit hält die Verbindung so lange wie die Offline-Session im Realm (Keycloak-Default 30 Tage ohne Nutzung) | Ohne Offline-Token wäre nach Ende der SSO-Session (Default 10 h) eine neue Anmeldung nötig. |

Dateien: [karibik/hindsight/claude-mcp.yaml](../../infrastructure/karibik/hindsight/claude-mcp.yaml) (ConfigMap,
Deployment, Service, IngressRoute, Middlewares, Cilium), `karibik/hindsight/claude-mcp-encrypted.env` (Secret
`hindsight-mcp-auth`: `client-secret`, `cookie-secret`),
[keycloak-id-config/client-claude-hindsight.yaml](../../infrastructure/karibik/keycloak-id-config/client-claude-hindsight.yaml),
`client-secret-claude-hindsight-encrypted.yaml` (derselbe `client-secret`), Gruppe in `groups.yaml`, Mitgliedschaft in
`hummler-user.yaml`.

**Connector in claude.ai anlegen (einmalig):**

1. Client-Secret lesen:
   `sops --config infrastructure/karibik/.sops.yaml -d infrastructure/karibik/hindsight/claude-mcp-encrypted.env | grep client-secret`
2. claude.ai → Einstellungen → Connectors → „Custom Connector hinzufügen“: Name `Hindsight`, URL
   `https://hindsight.hummler.com/mcp/hermes` (ohne `/` am Ende, muss zu `resource` passen), unter „Erweiterte
   Einstellungen“ OAuth Client ID `claude-hindsight` und das Secret.
3. „Verbinden“ → Login auf `id.hummler.com` als `hummli` → zurück in claude.ai. Danach im Chat über das
   Werkzeug-Menü einschalten. Der Connector gilt dann auch in Claude Desktop und Mobil.

**Prüfen:**

```bash
kubectl -n hindsight get pods -l app.kubernetes.io/name=hindsight-mcp-auth
curl -s https://hindsight.hummler.com/.well-known/oauth-protected-resource/mcp/hermes          # JSON
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://hindsight.hummler.com/mcp/hermes        # 401
curl -s -D - -o /dev/null -X POST https://hindsight.hummler.com/mcp/hermes | grep -i www-auth  # resource_metadata=…
kubectl -n hindsight logs deploy/hindsight-mcp-auth --tail=50                                   # Auth-Fehler mit Grund
```

**Stolpersteine:**

- **„Couldn't reach the MCP server“** in claude.ai, Proxy sieht Anfragen, Keycloak nicht → Discovery: die
  Metadaten-URL oben muss JSON liefern und `resource` exakt der eingetragenen URL entsprechen.
- **„Authorization with the MCP server failed“** → Client-Secret oder Rückweg falsch (Keycloak-Log `invalid_redirect_uri`
  / `unauthorized_client`), oder der Proxy lehnt das Token ab (Log: `audience`, `issuer`, `403` = Gruppe fehlt).
- **Proxy startet nicht** (`failed to discover OIDC configuration`) → Egress zu den Traefik-Pods (8443) oder
  `id.hummler.com` nicht erreichbar.
- **Lange Antworten brechen ab** → `timeout` der Upstreams (300 s) in der ConfigMap; danach
  `hindsight-mcp-auth/config-version` im Deployment hochzählen (eine geänderte ConfigMap startet den Pod nicht neu).
- **claude.ai meldet nach dem Login „Anfrage … abgelehnt“, Proxy-Log `Invalid authorization via session (unauthorized)` mit
  `POST /mcp/hermes … 403`** → im Token fehlt die Gruppe `hindsight-mcp`. Am 2026-12-22 so passiert: Crossplane hatte die
  neu ergänzte Gruppe in `hummler-user.yaml` nie übernommen (`groupIdsRefs` werden per Default nur aufgelöst, solange
  `groupIds` leer ist), meldete aber `Synced=True`. Seitdem `policy.resolve: Always` an jedem Eintrag. Prüfen:
  `kubectl -n keycloak-id-config get groups.user.keycloak.m.crossplane.io hummler-hummli-groups -o yaml` (Anzahl in
  `groupIds` = Anzahl in `groupIdsRefs`). Danach den Connector in claude.ai trennen und neu verbinden (neues Token).
- **Zugang entziehen** → `hummli` aus der Gruppe `hindsight-mcp` nehmen (in `hummler-user.yaml`, `exhaustive: false`:
  zusätzlich in der Konsole entfernen) oder den Connector in claude.ai trennen; Offline-Sessions des Clients in der
  Keycloak-Konsole (Clients → `claude-hindsight` → Sessions) beenden.

Alle Tools des MCP-Servers stehen zur Verfügung, auch Löschen von Memories und Banks. Einschränken ginge nur global über
`HINDSIGHT_API_MCP_ENABLED_TOOLS` (gilt dann auch für Claude Code und Hoppler).

## 4h. GitLab Runner – CI-Jobs für gitlab.com (vorbereitet 2026-11-25)

Ein **Gruppen-Runner** für `einfach-genossenschaft` auf gitlab.com mit Kubernetes-Executor: Der Manager-Pod pollt
gitlab.com und startet **pro CI-Job einen eigenen Pod** (bis zu 10 gleichzeitig), der nach dem Job wieder
verschwindet.

### Entscheidungen (2026-11-25)

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Chart | Offizielles Chart `gitlab/gitlab-runner` `0.95.1` (Runner `19.6.1`) aus `https://charts.gitlab.io` | Der GitLab-Runner-Operator zielt auf OpenShift/OLM; auf Vanilla-Kubernetes ist das Chart der Upstream-Weg. Renovate bumpt die Version. |
| Skalierung | **Ein** Runner, `concurrent: 10`, je Job ein Pod | Der Manager ist nie der Engpass, mehr Replicas bringen nichts. Kein HPA/KEDA, kein Node-Autoscaling (zwei feste Hetzner-Nodes). Ein zweites HelmRelease nur für ein anderes **Profil** (z.B. Image-Builds mit eigenem Tag/Ressourcen). |
| Umfang | Gruppen-Runner `einfach-genossenschaft` (alle Projekte der Gruppe, u.a. `beg-verwaltung`) | Neue Projekte der Gruppe bekommen den Runner automatisch. `hummler-gbr` soll später dazukommen: ein Gruppen-Runner gehört zu genau einer Gruppe, also eigener Runner in GitLab (eigenes `glrt-`-Token) – zweiter `[[runners]]`-Eintrag bzw. zweites HelmRelease. |
| Ressourcen | Job: Request 250m/512Mi, Limit 2 CPU/4Gi; per CI-Variable bis 4 CPU/8Gi (`KUBERNETES_MEMORY_LIMIT` usw.). `services:` 2Gi, per `KUBERNETES_SERVICE_MEMORY_LIMIT` bis 8Gi. Helper klein | Requests klein, damit 10 Jobs planbar bleiben; Limits erlauben Burst. Worst Case alle 10 Jobs am Limit = 20 CPU/40Gi – deshalb die PriorityClass. |
| Node | Job-Pods per `node_selector` nur auf **barbossa** (16 CPU/64 GB; Stand 2026-11-25 ~51 GB frei) | gibbs hat nur 8 GB und trägt Control-Plane + Apps. Nachteil: fällt barbossa aus, läuft keine CI (bewusst in Kauf genommen). |
| Vorrang der Apps | PriorityClass `ci-low` (Wert −100, `preemptionPolicy: Never`) für Job-Pods | Wird es eng, bleiben Jobs Pending bzw. werden zuerst verdrängt, statt Apps zu blockieren. |
| Pod Security | Namespace `gitlab-runner` mit PSS **baseline** (audit/warn restricted), `privileged = false` | CI-Images laufen meist als root – restricted würde fast jeden Job abweisen. baseline verbietet weiter privileged/hostPath/hostNetwork, also **kein Docker-in-Docker**. Image-Builds rootless, siehe unten. |
| API-Zugriff | Manager: Role nur im Namespace (pods, attach/exec, log, secrets, events). Job-Pods: SA `gitlab-runner-job` **ohne** Token | CI-Code kommt nicht an die Kubernetes-API. |
| Netz | default-deny; Manager → kube-apiserver 6443 + `world` 443; Jobs → `world` 443 und 80 | Jobs ziehen aus beliebigen Registries (npm, Maven, PyPI, apt teils HTTP) – eine FQDN-Allowlist würde still brechen. `world` schließt Cluster-Pods aus: Jobs erreichen keine Apps im Cluster. |
| Cache | keiner (kein S3) | Kein MinIO auf karibik. Bei Bedarf später S3-Cache (DigitalOcean Spaces) über `runners.cache`. |
| Tags/Optionen | in der **GitLab-UI** beim Anlegen des Runners | Bei Runner-Auth-Tokens (`glrt-`) kommen Tags, „Run untagged jobs“, „Protected“ und Timeout aus GitLab, nicht aus `config.toml`. |

### Aufbau

| Datei | Inhalt |
| --- | --- |
| [base/helm-repository/gitlab.yaml](../../infrastructure/base/helm-repository/gitlab.yaml) | HelmRepository `https://charts.gitlab.io` |
| [base/apps/gitlab-runner/](../../infrastructure/base/apps/gitlab-runner/) | Namespace (PSS baseline), HelmRelease, SA `gitlab-runner-job`, PriorityClass `ci-low`, CiliumNetworkPolicies, default-deny |
| [karibik/gitlab-runner/](../../infrastructure/karibik/gitlab-runner/) | Overlay + Secret `gitlab-runner-token` (SOPS, `runner-token-encrypted.yaml`, aktuell Platzhalter) |
| [clusters/karibik/infrastructure.yaml](../../clusters/karibik/infrastructure.yaml) | Kustomization `gitlab-runner` (keine Abhängigkeiten, Healthcheck auf das HelmRelease) |

### Schritt 1 – Runner in GitLab anlegen

gitlab.com → Gruppe **einfach-genossenschaft** → **Build → Runners** → **New group runner**:

- **Tags**: z.B. `karibik`
- **Run untagged jobs**: an, wenn alle Jobs der Gruppe hier laufen sollen; aus, wenn nur Jobs mit Tag `karibik`
- Beschreibung `karibik`, **Maximum job timeout** z.B. 3600
- **Create runner** → Token `glrt-...` kopieren (wird nur einmal angezeigt). Den `gitlab-runner register`-Befehl
  der Seite **nicht** ausführen – das erledigt der Pod.

Optional: in den Projekten unter **Settings → CI/CD → Runners** die *Instance runners* abschalten, damit Jobs
nicht auf gitlab.com-SaaS landen und Compute-Minuten verbrauchen.

### Schritt 2 – Token eintragen (vor dem Push)

```powershell
sops infrastructure/karibik/gitlab-runner/runner-token-encrypted.yaml
```

`runner-token: glrt-REPLACE_ME` durch das echte Token ersetzen, speichern (sops verschlüsselt beim Schließen).
`runner-registration-token` bleibt leer. **Ohne echtes Token nicht pushen** – der Pod hinge sonst in einer
Restart-Schleife und der Healthcheck der Kustomization schlüge fehl.

### Schritt 3 – Rollout und prüfen

Commit/Push, dann:

```powershell
flux reconcile kustomization gitlab-runner --with-source
kubectl -n gitlab-runner get pods
kubectl -n gitlab-runner logs deploy/gitlab-runner
```

Erwartet: im Log „Runner registered successfully“ bzw. „Checking for jobs“, in GitLab steht der Runner auf
**online**. Test: Pipeline mit einem Job `tags: [karibik]` starten; während er läuft, zeigt
`kubectl -n gitlab-runner get pods` einen Pod `runner-...`.

### Image-Builds (falls nötig)

Docker-in-Docker braucht `privileged` und ist hier gesperrt. Rootless-Alternativen ohne Änderung am Runner:

- **BuildKit rootless** (`moby/buildkit:rootless` mit `buildctl-daemonless.sh`, unter baseline meist
  `BUILDKITD_FLAGS=--oci-worker-no-process-sandbox`)
- **Buildah** (`quay.io/buildah/stable`, `--isolation chroot`)
- ein gepflegter **Kaniko**-Fork (das Google-Original ist archiviert)

Werden Builds häufig und groß: zweites HelmRelease `gitlab-runner-build` mit eigenem Tag und höheren Limits.

### Stolpersteine

- **Runner in der UI gelöscht** → Pod startet mit „invalid token“ in einer Schleife: neuen Runner anlegen, Token
  per sops tauschen.
- **`unregisterRunners: true`** (Chart-Default): Beim Stoppen meldet sich der Manager ab; der Runner-Eintrag in
  GitLab bleibt, nur die Runner-Manager-Zeile verschwindet. Gewollt.
- **Jobs Pending mit „Insufficient cpu/memory“**: Requests addieren sich über alle laufenden Jobs; dann
  `concurrent` oder die Requests senken. `ci-low`-Jobs verdrängen keine Apps.
- **PSS-Warnungen** im Manager-Log (`would violate PodSecurity "restricted"`): nur audit/warn. Abgewiesen wird
  erst, was gegen baseline verstößt (z.B. `privileged: true`).
- **Jobs brauchen Cluster-Dienste** (z.B. Deploy per kubectl): bewusst nicht freigegeben. Deployments laufen über
  Flux (GitRepository wie `pro-makler`), nicht aus der Pipeline. Einzige Ausnahme: Reposilite (4i).
- **`resource_group` in bestehenden Pipelines** (z.B. `heavy-tests` in pro-makler): stammt aus der Zeit eines
  gemeinsamen Runners mit wenig RAM. Auf karibik hat jeder Job sein eigenes Memory-Limit; die Sperre kann für
  Jobs mit `tags: [karibik]` entfallen oder auf eine Gruppe pro Pipeline (`heavy-tests-$CI_PIPELINE_ID`)
  verkleinert werden. Echte Grenze ist dann die Summe der Requests auf barbossa.

## 4i. Reposilite – Maven-Proxy und Gradle-Cache für die CI (vorbereitet 2026-11-25)

Ziel: Gradle-Abhängigkeiten (inkl. **Jmix premium**) einmal im Cluster cachen, statt in jedem Job aus dem Internet
zu laden. Ist Reposilite nicht erreichbar, bauen die Jobs direkt gegen die offiziellen Repos weiter. Einmal im
Monat soll der Cache geleert werden (CronJob vorbereitet, aktuell auskommentiert).

### Entscheidungen (2026-11-25)

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Ansatz | **Maven-Proxy** statt gemeinsamem Gradle-User-Home | Ein beschreibbarer Gradle-Cache für parallele Container wird von Gradle nicht unterstützt (Lock-Kommunikation zwischen Prozessen geht über Pod-Grenzen nicht), es drohen Lock-Timeouts/kaputter Cache. Read-only-Cache (`GRADLE_RO_DEP_CACHE`) bräuchte einen Seed-Job mit Projektwissen. Harbor kann kein Maven. |
| Produkt | **Reposilite** `3.6.7`, Chart `reposilite/reposilite` `1.4.6` (`https://helm.reposilite.com/`) | Schlank (ein Container, <1 GB RAM), Mirrors mit Basic-Auth. Nexus CE wäre schwerer und hat Nutzungsgrenzen. |
| Repository | ein Repo `mirror`, `PUBLIC`, `store: true`, Mirrors: Maven Central → Gradle-Plugin-Portal → Jmix public → Jmix premium (mit Zugangsdaten) | Ein einziger URL für das Init-Skript. `PUBLIC` = anonymes Lesen inkl. Upstream-Fetch (im Code geprüft: `RepositoryAccessResolver`, `MirrorService`); Zugangsgrenze ist die Cilium-Policy. |
| Konfiguration | deklarativ per `--shared-configuration` aus SOPS-Secret `reposilite-shared-config` | GitOps statt Klick-Konfiguration in der DB; enthält die Jmix-Zugangsdaten. Änderungen in der Web-UI greifen nicht (Datei read-only gemountet). Kein Admin-Token, kein Ingress. |
| Fallback | Init-Skript prüft beim Build-Start Reposilite (2 s Connect/3 s Read); antwortet es nicht, bleiben die **Original-Repos** (Maven Central, Plugin-Portal, Jmix) unverändert – Warnung im Job-Log | Gradle springt bei einem *nicht erreichbaren* Repo nicht zum nächsten, sondern bricht ab (nur bei 404 sucht es weiter). Offizielle Repos einfach hinten anzuhängen wäre also kein Fallback. Fällt Reposilite mitten im Build aus, scheitert der Build → Retry. `REPOSILITE_REQUIRED=true` erzwingt den Proxy, `REPOSILITE_DISABLED=true` schaltet ihn ab. |
| Zugangsdaten in den Jobs | Secret `jmix-credentials` (SOPS, Overlay `karibik/gitlab-runner`) als Dateien nach `/gradle-secrets`; das Init-Skript setzt daraus `premiumRepoUser`/`premiumRepoPass`, falls das Projekt sie nicht selbst hat | Nur für den Fallback nötig (direkter Zugriff auf `global.repo.jmix.io`). Über Reposilite gehen sie nicht raus: Gradle sendet Basic-Auth erst nach einem 401. Preis: jeder Job der Gruppe kann sie lesen. Dieselben Werte stehen in der Reposilite-Konfiguration – beim Wechsel **beide** Dateien ändern. |
| Umleitung | Gradle-Init-Skript `init.d/reposilite.gradle` (ConfigMap `gradle-init`) in `GRADLE_USER_HOME=/gradle-home` (emptyDir) | Biegt jede http(s)-Maven-URL (Settings-, Plugin-, Buildscript-, Projekt-Repos) auf Reposilite um – **ohne Änderung an den Projekten**. Abschalten pro Job: `REPOSILITE_DISABLED=true`. |
| Speicher | eigenes PVC `reposilite-data` 30Gi, StorageClass `longhorn-cache` (1 Replik, kein Backup) | Reiner Cache, jederzeit neu ladbar. Dependency auf die Kustomization `hermes` (StorageClass). |
| Monatlich leeren | CronJob `reposilite-cache-cleanup`, 1. des Monats 03:30, löscht `/app/data/repositories/mirror/*` – **aktuell nicht aktiv** (in `base/apps/reposilite/kustomization.yaml` auskommentiert, Stand 2026-11-25); aktivieren = Zeile `cleanup-cronjob.yaml` wieder in `resources` | Reposilite selbst hat keine Ablauf-Regel für gecachte Artefakte. RWO-Volume → Job per `podAffinity` auf den Node des Reposilite-Pods. DB/Konfiguration bleiben. |
| Pod Security | Namespace `reposilite` PSS **restricted**, UID/GID 977 | Als Nicht-root startet das Entrypoint-Skript java direkt (kein chown/runuser); `fsGroup` macht das PVC beschreibbar, Logs in emptyDir. |
| Netz | Ingress 8080 nur von SA `gitlab-runner-job`; Egress `world` 443 | Jobs dürfen sonst keine Cluster-Dienste erreichen; Reposilite nur Upstreams über HTTPS. |

### Aufbau

| Datei | Inhalt |
| --- | --- |
| [base/helm-repository/reposilite.yaml](../../infrastructure/base/helm-repository/reposilite.yaml) | HelmRepository |
| [base/apps/reposilite/](../../infrastructure/base/apps/reposilite/) | Namespace, PVC, HelmRelease, Cleanup-CronJob, CiliumNetworkPolicies, default-deny |
| [karibik/reposilite/](../../infrastructure/karibik/reposilite/) | Overlay + `shared-config-encrypted.yaml` (Repos, Mirrors, Jmix-Zugangsdaten, aktuell Platzhalter) |
| [karibik/gitlab-runner/jmix-credentials-encrypted.yaml](../../infrastructure/karibik/gitlab-runner/jmix-credentials-encrypted.yaml) | Jmix-Zugangsdaten für den Fallback (Platzhalter), in die Job-Pods nach `/gradle-secrets` |
| [base/apps/gitlab-runner/gradle-init.gradle](../../infrastructure/base/apps/gitlab-runner/gradle-init.gradle) | Init-Skript (ConfigMap `gradle-init`), im Runner-HelmRelease als Volume + `environment` eingebunden |
| [clusters/karibik/infrastructure.yaml](../../clusters/karibik/infrastructure.yaml) | Kustomization `reposilite` (dependsOn longhorn, hermes) |

### Schritt 1 – Jmix-Zugangsdaten eintragen (vor dem Push)

```powershell
sops infrastructure/karibik/reposilite/shared-config-encrypted.yaml
```

`REPLACE_ME_PREMIUM_REPO_USER` / `REPLACE_ME_PREMIUM_REPO_PASS` durch `premiumRepoUser` / `premiumRepoPass` aus
dem Jmix-Account ersetzen (dieselben Werte wie in der lokalen `~/.gradle/gradle.properties`). Das JSON muss
gültig bleiben. Dieselben Werte für den Fallback:

```powershell
sops infrastructure/karibik/gitlab-runner/jmix-credentials-encrypted.yaml
```

### Schritt 2 – Rollout und prüfen

Push (zusammen mit dem Runner aus 4h), dann:

```powershell
kubectl -n reposilite get pods,pvc
kubectl -n reposilite logs deploy/reposilite
```

Vom Runner aus testen: Pipeline-Job mit `tags: [karibik]`, z.B.

```yaml
reposilite-check:
  image: curlimages/curl:8.11.1
  tags: [karibik]
  script:
    - curl -fsS -o /dev/null -w '%{http_code}\n' http://reposilite.reposilite.svc.cluster.local:8080/mirror/org/apache/commons/commons-lang3/3.17.0/commons-lang3-3.17.0.pom
```

Erwartet `200`. Danach einen Gradle-Build laufen lassen: Im Log steht
`[reposilite] Maven-Repositories werden auf … umgeleitet`, Jmix-premium-Abhängigkeiten werden aufgelöst.
Fallback testen: Job mit Variable `REPOSILITE_URL=http://reposilite.invalid:8080/mirror` → Log zeigt
`WARNUNG: … nicht erreichbar – Fallback`, der Build lädt direkt aus dem Internet (Jmix premium mit den Daten aus
`jmix-credentials`). Füllstand: `kubectl -n reposilite exec deploy/reposilite -- du -sh /app/data/repositories/mirror`.

Cleanup testweise auslösen:

```powershell
kubectl -n reposilite create job --from=cronjob/reposilite-cache-cleanup cleanup-test
kubectl -n reposilite logs job/cleanup-test
```

### Hinweise für die Projekte

- **`GRADLE_USER_HOME` nicht selbst setzen** (häufig `$CI_PROJECT_DIR/.gradle` für den GitLab-Cache). Sonst findet
  Gradle das Init-Skript nicht und lädt wieder direkt aus dem Internet. Der GitLab-`cache:` für `.gradle` ist mit
  Reposilite überflüssig.
- Der Gradle-Wrapper lädt die **Distribution** weiterhin pro Job von `services.gradle.org` (kein Maven-Artefakt).
- Neue Upstream-Repos (z.B. Vaadin-Prereleases) brauchen einen weiteren `proxied`-Eintrag – sonst liefert der
  Proxy 404, weil das Init-Skript auch diese URL umbiegt.
- Init-Skript braucht Gradle ≥ 6.8 (`dependencyResolutionManagement`).

### Stolpersteine

- **Reposilite startet nicht / Konfiguration ignoriert**: JSON im Secret ungültig → `sops -d … | jq` prüfen.
  Schlüssel stammen aus `MavenSettings.kt` (Reposilite 3.6), nicht aus der Doku.
- **401 von Jmix premium im Reposilite-Log**: Zugangsdaten falsch oder Abo abgelaufen.
- **Artefakt-Typ fehlt** (404 trotz Upstream): `allowedExtensions` je Mirror erweitern (aktuell Default + `.zip`,
  `.klib`).
- **Cleanup-Job Pending**: podAffinity findet keinen laufenden Reposilite-Pod (z.B. während eines Rollouts).
- **Rollout hängt**: RWO-Volume; deshalb `maxSurge: 0` (alter Pod geht zuerst).

## 4j. Kimai – Umzug von captain-kube nach karibik (Phase 3, Design 2026-12-07)

> **Stand 2026-12-15: umgezogen.** Test-Rollout PR #211/#213 (Haupt-Host fest `time.hummler.com`), Cutover am
> selben Abend: Dump 55 MB, alle 35 Tabellen mit identischen Zeilenzahlen (20 Nutzer, 2.542 Zeiteinträge),
> Ausfall ca. 5 Minuten. Lokale Sicherungen bei Manuel unter `~/Backups/kimai-cutover-2026-12-15/`.
> Abweichungen vom Plan:
> - `mariadb-dump --routines --events` scheitert auf captain-kube (`mysql.proc` nach dem Upgrade 11.8 → 12.3 nie
>   per `mariadb-upgrade` angepasst). Kimai hat keine Routinen, Events, Trigger oder Views, also ohne diese
>   Optionen gedumpt.
> - Die TLS-Secrets der alten Hosts (`kimai-app-tls`, `kimai-cloud-tls`, `kimai.kube.hummler.com-tls`, gültig bis
>   2027-01-21) wurden einmalig von captain-kube nach karibik kopiert. Damit funktionieren die Hosts direkt
>   nach dem DNS-Umzug, ohne auf HTTP-01 zu warten; cert-manager erneuert sie danach selbst.
> - Hosts: Nach dem Cutover hat Manuel `time.hopps.app` und `kimai.kube.hummler.com` gestrichen (nicht mehr
>   gebraucht, es gibt `time.hummler.com`). Auf karibik laufen nur `time.hummler.com` und `time.hopps.cloud`.
> - Nach `flux resume` blieb das Deployment auf 0 (Helm erkennt die manuelle Skalierung nicht als Drift);
>   von Hand wieder auf 1 skaliert.
> - Beim Start meldet Kimai auf karibik `Allowed memory size of 134217728 bytes exhausted` beim Cache-Neuaufbau
>   (`kimai:install`/`kimai:reload`); die Seiten liefern trotzdem 200. Offen: prüfen, ob das auf captain-kube
>   genauso war, sonst `memory_limit` erhöhen.

[Kimai](https://www.kimai.org/) ist die Zeiterfassung (20 Nutzer, ~2.500 Zeiteinträge, täglich in Benutzung,
auch über die Kunden-Hosts `time.hopps.cloud` / `time.hopps.app`). Es ist die **erste App aus Phase 3** und
hängt an nichts aus Phase 2: Login ist Kimai-intern (kein Keycloak), kein oauth2-proxy, kein Monitoring.
Der Umzug kann deshalb vor dem Keycloak-Cutover stattfinden.

### Ist-Stand auf captain-kube (erhoben 2026-12-07)

| | captain-kube | karibik (Ziel) |
| --- | --- | --- |
| Chart / Image | `kimai2` 5.0.17 (robjuz), `kimai/kimai2:2.70.1` | identisch (gleiche Base) |
| Datenbank | MariaDB Galera (Operator), DB `kimai`, 54 MB, 35 Tabellen, MariaDB 12.3 | MariaDB Galera läuft seit 2026-11-03, MariaDB 12.3; `Database`/`User`/`Grant` für kimai sind in der Base und im Overlay per Delete-Patch ausgeblendet |
| Volume | Longhorn-PVC 4 Gi, **32 KB belegt** (nur leerer Ordner `fonts/`) | neue PVC, nichts zu kopieren |
| Plugins, Mailer | keine; `mailer-url` ist `null` | kein SMTP-Egress nötig |
| Hosts | `kimai.kube.hummler.com` (= `kimai.${DOMAIN}`), `time.hopps.cloud`, `time.hopps.app` | `time.hummler.com` als Haupt-Host, die drei alten Hosts kommen beim Cutover dazu |
| Secret | `kimai-secret` (SOPS, Keys `app-secret`, `admin-password`, `mailer-url`, `database-url`, `mariadb-password`); `database-url` zeigt auf `mariadb-galera.mariadb:3306` | gleiche Werte, neu verschlüsselt; Service-Name ist auf karibik identisch |
| Cilium | keine Policies im Namespace `kimai` | default-deny + Allow-Regeln (siehe Entscheidungen) |

**Es zieht also nur die Datenbank um** (ein logischer Dump). Kein Volume-Umzug, keine Versionsmigration,
kein Mail-Setup.

### Ziele, Nicht-Ziele, Anti-Ziele

- **Ziel:** Kimai läuft auf karibik mit allen Daten und unter allen bisherigen Hostnamen; captain-kube
  bedient Kimai nicht mehr. Ausfall für die Nutzer: ein angekündigtes, kurzes Wartungsfenster.
- **Ziel:** Vor dem Fenster ist der komplette Stack auf karibik (Traefik → Kimai → MariaDB, Zertifikat,
  Policies) bereits einmal durchgetestet.
- **Nicht-Ziel:** Kimai-Login auf Keycloak umstellen, Monitoring, Upgrade von Chart oder Image. Alles
  bleibt wie es ist, nur der Cluster wechselt.
- **Nicht-Ziel:** captain-kube aufräumen. Das passiert in Phase 4.
- **Anti-Ziel:** Datenverlust – ein Zeiteintrag, der zwischen Dump und Umschaltung auf captain-kube landet,
  wäre weg. Deshalb wird Kimai dort **vor** dem Dump gestoppt und danach nicht wieder gestartet.
- **Anti-Ziel:** Die alte Datenbank auf captain-kube verlieren, bevor karibik sich bewährt hat
  (Rückfallebene).

### Entscheidungen (2026-12-07)

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Ablauf | **Vorbereiten, dann kurzes Fenster** (Muster wie Keycloak 4c): Commit 1 rollt Kimai auf karibik mit **leerer DB** unter `time.hummler.com` aus und wird getestet. Im Fenster: Kimai auf beiden Clustern stoppen, Dump, Restore (ersetzt die Test-Tabellen), karibik wieder hoch, Hosts ergänzen, DNS. | Alles Unbekannte (Policies, Ingress, Zertifikat, DB-Zugang) zeigt sich vor dem Fenster, nicht während Kimai für alle aus ist. Verworfen: *alles in einem Commit im Fenster* (ungeprüft), *Operator-Restore aus dem DigitalOcean-Backup* (stellt den ganzen Server wieder her, nicht eine DB), *Longhorn-Volume kopieren* (leer). |
| Wartungsfenster | Kimai wird auf captain-kube **vor** dem Dump gestoppt und bleibt aus; Manuel zieht die DNS-Einträge direkt um. | Dort werden aktiv Zeiten gebucht; ein Parallelbetrieb mit zweitem Sync lohnt bei 54 MB nicht. |
| Datentransfer | `mariadb-dump --single-transaction` im Pod `mariadb-galera-0` auf captain-kube → lokale Datei → `mariadb` im Pod `mariadb-galera-0` auf karibik (per `kubectl exec -i`). Der Dump enthält `DROP TABLE IF EXISTS` und ersetzt damit die Tabellen des Test-Rollouts. | 54 MB, gleiche MariaDB-Version auf beiden Seiten, Kontexte `captain-kube` und `karibik` sind lokal vorhanden. |
| Cilium-Policies | **in der Base** (`base/apps/kimai/policies/networkPolicy.yaml`), wie bei hermes/hindsight/renovate: default-deny + allow-acme aus `base/ciliumNetworkPolicy`, Traefik → Kimai (8001), Kimai → MariaDB-Pods (SA `mariadb-galera`, Namespace `mariadb`, 3306). | Die Base gilt bis zum Cutover auch auf captain-kube. Geprüft am 2026-12-07: Traefik (Namespace `traefik`, SA `traefik`), MariaDB (SA `mariadb-galera`) und das Kimai-Pod-Label (`app.kubernetes.io/name: kimai2`, Port 8001) sind auf beiden Clustern gleich; der Namespace `mariadb` hat auf keinem Cluster eigene Ingress-Policies; CoreDNS trägt auf beiden `k8s-app: kube-dns`; im Access-Log auf captain-kube (23 h) sprechen nur Traefik und localhost den Pod an. Policies lösen keinen Pod-Neustart aus. Nach dem Push von Commit 1 wird Kimai auf captain-kube trotzdem sofort gegengeprüft. |
| Secret | `kimai-secret` wird aus `infrastructure/captain-kube/kimai/secret-encrypted.env` entschlüsselt und mit `infrastructure/karibik/.sops.yaml` **neu verschlüsselt** (`sops -d … \| sops -e`). | Gleicher age-Recipient auf beiden Clustern, aber die Datei soll zum karibik-Regelwerk gehören (Manuel, 2026-12-07). Inhalt unverändert, `database-url` passt (gleicher Service-Name). |
| DB-Verbindung | Weiterhin direkt `mariadb-galera.mariadb:3306`, nicht über MaxScale. | Wie auf captain-kube; keine Verhaltensänderung im Umzug. |
| Hostnamen | Haupt-Host fest **`time.hummler.com`** (Manuel, 2026-12-15: statt `kimai.${DOMAIN}` bzw. einer neuen Variable; `*.hummler.com` zeigt bereits auf den karibik-LB, das Zertifikat kommt also schon im Test-Rollout). Er wird im karibik-Overlay über `ingress.hostname` gesetzt. Beim Cutover kommen `time.hopps.cloud`, `time.hopps.app` (Base) und **`kimai.kube.hummler.com`** (karibik-Overlay, als Zusatz-Host) dazu. Die **Base bleibt unverändert** (auch `TRUSTED_HOSTS`); der Zusatz-Host kommt im karibik-Overlay über `patch-hosts.yaml`, das `ingress.extraHosts`/`extraTls` **und** den `TRUSTED_HOSTS`-PostRenderer komplett ersetzt. | Kunden nutzen `time.*`; `kimai.kube.hummler.com` bleibt, damit alte Lesezeichen weiter funktionieren (Manuel, 2026-12-07). Eine Änderung am HelmRelease der Base würde auf captain-kube ein Helm-Upgrade mit `updateStrategy: Recreate` auslösen – rund eine Minute Ausfall mitten im Betrieb (Reviewer-Hinweis). Commit 1 ändert die Base daher nur um die Policies. Vor dem DNS-Umzug stehen die alten Hosts **nicht** im karibik-Ingress: cert-manager könnte sie nicht ausstellen (HTTP-01 landet auf captain-kube) und würde gegen Let's-Encrypt-Limits anlaufen. |
| Alte Instanz | Nach dem Cutover bleibt Kimai auf captain-kube **in Git**, aber mit `replicaCount: 0` (Patch im captain-kube-Overlay). Namespace, Secret und die `Database`/`User`/`Grant`-CRs bleiben stehen. | Der mariadb-operator hat `cleanupPolicy: Delete` als Default: wird die `Database`-CR gelöscht (z. B. durch Prune des Namespace `kimai`), **droppt der Operator die Datenbank**. Die alte DB ist die Rückfallebene bis Phase 4. |
| Rollback | Bis zum DNS-Umzug: Kimai auf captain-kube wieder auf 1 skalieren, nichts sonst nötig. Nach dem DNS-Umzug: DNS zurück + skalieren; Einträge, die inzwischen auf karibik gemacht wurden, müssten per Dump zurückgespielt werden. | captain-kube wird im ganzen Ablauf nicht verändert, nur gestoppt. |

### Aufbau

| Datei | Inhalt |
| --- | --- |
| [base/apps/kimai/policies/](../../infrastructure/base/apps/kimai/policies/) | **neu:** CiliumNetworkPolicies Traefik → Kimai (8001), Kimai → MariaDB (3306), dazu default-deny und allow-acme aus `base/ciliumNetworkPolicy`. Eigener Unterordner mit `namespace: kimai`, damit die Base-Kustomization selbst kein `namespace:` braucht |
| [base/apps/kimai/kustomization.yaml](../../infrastructure/base/apps/kimai/kustomization.yaml) | ergänzt um `policies` |
| [karibik/kimai/kustomization.yaml](../../infrastructure/karibik/kimai/kustomization.yaml) | **neu:** Overlay auf `../../base/apps/kimai`, Secret `kimai-secret` aus `secret-encrypted.env`, Patch `patch-hosts.yaml` |
| [karibik/kimai/secret-encrypted.env](../../infrastructure/karibik/kimai/secret-encrypted.env) | **neu:** Inhalt von captain-kube, mit karibik-Regel verschlüsselt |
| [karibik/kimai/patch-hosts.yaml](../../infrastructure/karibik/kimai/patch-hosts.yaml) | **neu:** HelmRelease-Patch für `ingress.extraHosts`/`extraTls` und den `TRUSTED_HOSTS`-PostRenderer. Commit 1: `ingress.hostname: time.hummler.com`, leere Listen, `TRUSTED_HOSTS` nur `localhost\|time.hummler.com`. Cutover: `time.hopps.cloud`, `time.hopps.app`, `kimai.kube.hummler.com` |
| [karibik/mariadb/kustomization.yaml](../../infrastructure/karibik/mariadb/kustomization.yaml) | die drei Delete-Patches für `Database`/`User`/`Grant` kimai **entfernen** |
| [clusters/karibik/infrastructure.yaml](../../clusters/karibik/infrastructure.yaml) | **neu:** Kustomization `kimai` (dependsOn `longhorn`, `traefik`, `cluster-issuer` – **bewusst nicht** `mariadb`, siehe unten; healthCheck HelmRelease `kimai`; SOPS; `substituteFrom cluster-secrets`) |
| [captain-kube/kimai/](../../infrastructure/captain-kube/kimai/) | **nach dem Cutover:** Patch `replicaCount: 0` |
| diese Datei | Phase-3-Tabelle, Abschnitt 4b (Hinweis auf die Delete-Patches streichen) |

**Reihenfolge (Reviewer-Hinweis 2026-12-07):** Die `Database`/`User`/`Grant`-CRs liegen in der Kustomization
`mariadb`, aber im Namespace `kimai`, den erst die Kustomization `kimai` anlegt; die `User`-CR liest zudem
`mariadb-password` aus `kimai-secret` (ebenfalls aus `kimai`). Hätte `kimai` ein `dependsOn: mariadb`,
verklemmte sich Commit 1: `mariadb` scheitert mit `namespaces "kimai" not found`, `kimai` wartet auf
`mariadb`. Deshalb **kein** `dependsOn: mariadb` (wie auf captain-kube). Ablauf nach dem Push: `kimai`
legt Namespace und Secret an, Kimai crashloopt kurz ohne DB; `mariadb` ist einige Minuten `Ready=False`,
bis der nächste Retry die CRs anlegt; dann läuft alles. **Nicht** als Abkürzung `kimai-db.yaml` von
`base/apps/mariadb` nach `base/apps/kimai` verschieben: auf captain-kube würde `mariadb` die `Database`-CR
prunen und der Operator die produktive DB droppen (`cleanupPolicy: Delete`).

Weitere Hinweise aus dem Review: `sops -e` aus stdin braucht `--filename-override`, damit die karibik-Regel
aus `infrastructure/karibik/.sops.yaml` greift. Kein `namespace:` in die Base-Kustomization setzen, sonst
rutscht die `HelmRepository kimai` aus `flux-system` heraus.

### Schritt 1 – Test-Rollout auf karibik (Commit 1)

1. Dateien wie unter „Aufbau“ anlegen; `patch-hosts.yaml` mit leeren Listen.
2. Push. Prüfen: `flux --context karibik get kustomizations kimai mariadb`,
   `kubectl --context karibik -n kimai get pods,ingress,certificate,database,user,grant`.
3. Kimai legt beim ersten Start Schema und Admin (`${EMAIL}` / `admin-password`) in der leeren DB an.
   Login über `https://time.hummler.com` testen; nichts konfigurieren, der Stand wird im
   Cutover überschrieben.
4. captain-kube gegenprüfen (die Base-Policies gelten dort jetzt auch): Login auf `time.hopps.cloud`,
   `kubectl --context captain-kube -n kimai get cnp`, Hubble/Logs auf Drops.

### Schritt 2 – Wartungsfenster (Cutover)

Vorher: Nutzer informieren. Dauer: ca. 15–30 Minuten.

1. **captain-kube stoppen:** `flux --context captain-kube suspend hr kimai -n kimai`, dann
   `kubectl --context captain-kube -n kimai scale deploy kimai-kimai2 --replicas=0`. Ab jetzt keine
   Buchungen mehr.
2. **Dump:** im Pod `mariadb-galera-0` (Container `mariadb`) auf captain-kube
   `mariadb-dump -uroot -p"$MARIADB_ROOT_PASSWORD" --single-transaction --routines --triggers --events kimai`
   → lokale Datei `kimai-<datum>.sql`. Zeilen zählen und `SELECT COUNT(*)` auf `kimai2_timesheet`
   notieren (Vergleichswert).
3. **karibik stoppen:** `flux --context karibik suspend kustomization kimai`, HelmRelease suspenden,
   `kubectl --context karibik -n kimai scale deploy kimai-kimai2 --replicas=0`.
4. **Restore:** `kubectl --context karibik -n mariadb exec -i mariadb-galera-0 -c mariadb -- sh -c
   'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" kimai' < kimai-<datum>.sql`. Danach Zählwerte
   vergleichen (`kimai2_users` = 20, `kimai2_timesheet` wie in Schritt 2).
5. **Commit 2 (Cutover):** `patch-hosts.yaml` auf die drei alten Hosts erweitern, pushen,
   `flux --context karibik resume kustomization kimai` (+ HelmRelease). Kimai startet, führt
   `kimai:install` aus (keine Migration, gleiche Version) und ist unter `time.hummler.com` mit
   den echten Daten erreichbar: Login mit einem bestehenden Nutzer, letzte Einträge prüfen.
6. **DNS (Manuel):** `kimai.kube.hummler.com`, `time.hopps.cloud`, `time.hopps.app` → karibik-LB
   `2.31.111.21` („port-royal“; nicht `142.132.246.190`, das ist der Control-Plane-LB für Port 6443). cert-manager stellt die drei Zertifikate aus, sobald HTTP-01 auf karibik ankommt
   (bei Backoff: betroffene `Certificate` im Namespace `kimai` löschen, ingress-shim legt sie neu an).
7. Alle vier Hosts im Browser prüfen (Zertifikat, Login, Timer starten/stoppen).

### Schritt 3 – Nacharbeiten

- **Commit 3:** captain-kube-Overlay `replicaCount: 0`, HelmRelease dort wieder resumen (Flux setzt den
  Stand aus Git, Deployment bleibt bei 0). Phase-3-Tabelle und 4b aktualisieren.
- captain-kube **nicht** aus `clusters/captain-kube/infrastructure.yaml` entfernen (siehe Entscheidung
  „Alte Instanz“). Aufräumen erst in Phase 4 mit dem ganzen Cluster.
- Das Secret `kimai-secret` auf captain-kube und die lokale Dump-Datei nach bewährtem Betrieb löschen.

### Dem Umsetzenden überlassen

- Aufbau des Patches `patch-hosts.yaml` (Strategic-Merge auf `spec.values.ingress` und
  `spec.postRenderers`; Listen werden dabei komplett ersetzt, also stets alle Hosts bzw. den ganzen
  PostRenderer eintragen) inklusive Secret-Namen der TLS-Zertifikate und der `TRUSTED_HOSTS`-Regex.
- Timeout/Interval der Kustomization (Vorschlag: wie die anderen Apps, 5m/10m).

---

## 4k. Vaultwarden – Umzug von captain-kube nach karibik (Phase 3, Design 2026-12-15)

> **Stand 2026-12-15: umgezogen.** Test-Rollout PR #216, Cutover am selben Abend, Ausfall ca. 5 Minuten. DB: alle
> 29 Tabellen, 29 PK / 5 Unique / 34 FK, 48 Diesel-Migrationen, Zählwerte identisch (16 Nutzer, 31 Einträge,
> 2 Organisationen, 27 Geräte, 4 Collections). Volume: `rsa_key.pem` byte-identisch, `config.json`-`domain` auf
> `https://vault.hummler.com`. Lokale Sicherungen bei Manuel unter `~/Backups/vaultwarden-cutover-2026-12-15/`.
> Abweichungen vom Plan:
> - Der Zalando-Dump enthält Extensions (`pg_stat_statements`, `pg_stat_kcache`, `set_user`) und die Schemas
>   `metric_helpers`/`user_management`. Die darf die Rolle `vaultwarden` nicht anlegen, daher per
>   `pg_restore -l` nur die `public`-Objekte (TABLE, TABLE DATA, SEQUENCE …, CONSTRAINT, FK CONSTRAINT, INDEX,
>   DEFAULT) in eine Liste gefiltert und mit `-L` eingespielt. `/tmp` ist im CNPG-Pod read-only, die Dateien
>   lagen kurz unter `/run/vw-restore`.
> - Die Volumes kamen per Hilfs-Pod (Image `vaultwarden/server`, UID 1001) in die PVCs.
> - Log-Hinweis beim Start: `TRASH_AUTO_DELETE_DAYS` ungültig (aus den Chart-Defaults), Default greift.

[Vaultwarden](https://github.com/dani-garcia/vaultwarden) ist der Passwort-Tresor (Bitwarden-kompatibel). Es hängt
an nichts aus Phase 2: Login ist Vaultwarden-intern, kein Keycloak/SSO, kein oauth2-proxy. Ablauf wie Kimai (4j):
erst Test-Rollout mit leerer DB, dann kurzes Wartungsfenster.

### Ist-Stand auf captain-kube (erhoben 2026-12-15)

| | captain-kube | karibik (Ziel) |
| --- | --- | --- |
| Chart / Image | `vaultwarden` 0.46.4 (guerzon), `vaultwarden/server:1.37.5-alpine`, `resourceType: Deployment`, `Recreate` | identisch (gleiche Base) |
| Datenbank | Zalando `postgres-cluster` (PG 16.9), DB `vaultwarden`, 9,8 MB: 16 Nutzer, 31 Einträge, 2 Organisationen, 27 Geräte, 0 Attachments, 0 Sends, **keine 2FA-Einträge** | CNPG `postgres-cluster` (PG 17.4); DB und Rolle `vaultwarden` existieren seit Phase 1 (`cloudnative-pg-cluster/database.yaml`, gleiches Passwort wie auf captain-kube) |
| Volume `/data` (5 Gi) | `rsa_key.pem` (signiert die Login-Tokens), `config.json` (Admin-Panel-Einstellungen, **überschreibt Env**), `icon_cache` (244 KB) | wird kopiert |
| Volume `/files` (5 Gi) | leer (keine Attachments) | wird kopiert (leer) |
| `config.json` | u. a. `domain: https://vault.kube.hummler.com`, SMTP ALL-INKL, `disable_icon_download: false`, `signups_allowed: false`, `invitations_allowed: true` | gleich, nur `domain` → `https://vault.hummler.com` |
| Hosts | `vault.kube.hummler.com` (= `vault.${DOMAIN}`), `vault.hopps.cloud` | Haupt-Host `vault.hummler.com`; `vault.hopps.cloud` beim Cutover |
| Secret | `vaultwarden-secret`: `secret-uri`, `ADMIN_TOKEN`, `smtp_username`, `smtp_password` | gleiche Werte, `secret-uri` zeigt auf `postgres-cluster-rw.cnpg-cluster:5432` |
| Cilium | keine Policies im Namespace | default-deny + Allow-Regeln (nur karibik-Overlay) |

### Entscheidungen

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Haupt-Host | fest **`vault.hummler.com`**, wie `time.hummler.com` bei Kimai. Gesetzt im karibik-Overlay (`patch-helm-release.yaml`: `domain`, `ingress.hostname`, `additionalHostnames: []`). | `*.hummler.com` zeigt schon auf karibik, das Zertifikat kommt im Test-Rollout. Base bleibt unverändert, damit captain-kube kein Helm-Upgrade (Recreate) bekommt. |
| `domain` | Nach dem Cutover `https://vault.hummler.com`; dafür im kopierten `config.json` den Wert `domain` ändern. | `config.json` gewinnt gegen die Env-Variable. Da niemand WebAuthn/FIDO2-2FA nutzt (keine `twofactor`-Zeilen), hängt nichts an der alten Domain außer Links in Mails. |
| Alte Hosts | Nur **`vault.hopps.cloud`** kommt beim Cutover als `additionalHostnames` dazu; `vault.kube.hummler.com` entfällt (Manuel, 2026-12-15). | Kaum Bitwarden-Clients im Einsatz; wer `vault.kube.hummler.com` eingetragen hat, stellt auf `vault.hummler.com` um. |
| Zertifikat der alten Hosts | Erst DNS umstellen (eigene A-Records, Wildcards nicht anfassen), **dann** den Host-PR mergen. | Das Chart kennt nur ein `tlsSecret` für alle Hosts; cert-manager stellt dann ein Zertifikat mit allen Namen per HTTP-01 aus. Zeigt DNS noch auf captain-kube, scheitert das. Bis zur Ausstellung (ca. 1 Minute) liefern die alten Hosts ein Zertifikat-Fehler. |
| Cilium-Policies | **nur im karibik-Overlay** (`karibik/vaultwarden/policies/`): default-deny, allow-acme, Traefik → 8080, → CNPG 5432, → SMTP `w01d5c3f.kasserver.com:465` (FQDN), → world 80/443 (Icon-Download). | Anders als bei Kimai nicht in der Base: auf captain-kube spricht Vaultwarden mit Zalando und hätte andere Regeln gebraucht; captain-kube soll bis zum Cutover unberührt bleiben. |
| Datentransfer DB | `pg_dump -Fc` aus Zalando (`postgres-cluster-0`), auf karibik `DROP SCHEMA public CASCADE; CREATE SCHEMA public AUTHORIZATION vaultwarden;` (ersetzt die Test-Tabellen), dann `pg_restore --no-owner --role=vaultwarden`. | 10 MB, PG 16 → 17 per logischem Dump unproblematisch. |
| Datentransfer Volume | `tar` von `/data` und `/files` aus dem laufenden Pod auf captain-kube (Inhalt ist bis auf den Icon-Cache statisch), auf karibik per Hilfs-Pod (UID 1001, PSS restricted) in die PVC `vaultwarden-data`/`vaultwarden-files` entpacken, `domain` in `config.json` setzen. | Ohne `rsa_key.pem` wären alle Clients abgemeldet; ohne `config.json` fehlen SMTP- und Admin-Einstellungen. |
| Backups | Vor dem Fenster lokal bei Manuel: `pg_dump` (custom + SQL), `tar` beider Volumes, Testdatenbank von karibik. | Passwort-Tresor. |
| Alte Instanz | Nach dem Cutover `replicas: 0` im captain-kube-Overlay; Zalando-DB und PVCs bleiben bis Phase 4 (`keepPvc: true`). | Rückfallebene. |

### Schritt 1 – Test-Rollout (Commit 1)

| Datei | Inhalt |
| --- | --- |
| [karibik/vaultwarden/kustomization.yaml](../../infrastructure/karibik/vaultwarden/kustomization.yaml) | Overlay auf `../../base/apps/vaultwarden`, `policies`, Patch, Secret |
| [karibik/vaultwarden/patch-helm-release.yaml](../../infrastructure/karibik/vaultwarden/patch-helm-release.yaml) | `domain`/`hostname` `vault.hummler.com`, keine Zusatz-Hosts |
| [karibik/vaultwarden/policies/](../../infrastructure/karibik/vaultwarden/policies/) | CiliumNetworkPolicies (eigener Ordner mit `namespace: vaultwarden`) |
| [karibik/vaultwarden/secret-encrypted.env](../../infrastructure/karibik/vaultwarden/secret-encrypted.env) | Werte von captain-kube, `secret-uri` auf CNPG umgeschrieben |
| [clusters/karibik/infrastructure.yaml](../../clusters/karibik/infrastructure.yaml) | Kustomization `vaultwarden` (dependsOn longhorn, traefik, cluster-issuer, cloudnative-pg-cluster) |

Prüfen: `flux --context karibik get ks vaultwarden`, Pod, Zertifikat, `https://vault.hummler.com` zeigt die Login-Seite
(Vaultwarden legt das Schema in der leeren DB an). Nichts anlegen, wird überschrieben.

### Schritt 2 – Wartungsfenster (ca. 15–30 Minuten)

1. Backups lokal ziehen (siehe Entscheidungen), Zählwerte notieren (`users`, `ciphers`, `organizations`, `devices`).
2. captain-kube: `flux suspend hr vaultwarden -n vaultwarden`, Deployment auf 0.
3. Finalen `pg_dump -Fc` ziehen.
4. karibik: Kustomization und HelmRelease suspenden, Deployment auf 0.
5. DB-Restore wie oben, Zählwerte vergleichen.
6. Volumes per Hilfs-Pod einspielen, `domain` in `config.json` auf `https://vault.hummler.com`.
7. karibik resumen, Deployment auf 1 (Helm sieht die Handskalierung nicht als Drift). Login auf
   `https://vault.hummler.com` mit einem bestehenden Konto (Manuel).
8. DNS (Manuel): eigener A-Record `vault.hopps.cloud` → `2.31.111.21` (Wildcard `*.hopps.cloud` nicht anfassen).
9. Commit 2: `vault.${DOMAIN_2}` als `additionalHostnames`, captain-kube-Overlay `replicas: 0`; danach HelmRelease auf
   captain-kube resumen.

### Rollback

Bis Schritt 8: Vaultwarden auf captain-kube wieder auf 1, sonst nichts. Danach DNS zurück; auf karibik geänderte
Einträge müssten per Dump zurückgespielt werden.

---

## 4l. Minecraft – Umzug beider Server von captain-kube nach karibik (Phase 3, Design 2026-12-15)

> **Stand 2026-12-16: umgezogen.** Beide Welten (`/data` komplett) per Hilfs-Pod und `tar` über Manuels Mac
> nach karibik kopiert, Dateizahl und Prüfsumme von `level.dat` identisch. Lokale Sicherungen unter
> `~/Backups/minecraft-cutover-2026-12-16/`. Auf karibik läuft nur **Mittelerde** (`mittelerde.hummli.de`, SRV auf
> Port 25566 → `2.31.111.21`); Vanilla wird vorerst nicht gebraucht und steht mit Welt in der PVC auf
> `replicaCount: 0`. Auf captain-kube beide auf 0 (`patch-replicas.yaml`), PVCs bleiben bis Phase 4 stehen.

Zwei Server aus dem Chart `itzg/minecraft` (5.4.1): **minecraft** (Vanilla, `version: LATEST`, Port 25565) und
**minecraft-mittelerde** (Fabric 1.20.1 mit Homestead-Modpack, `image.tag: java21`, Port 25566). Keine
Datenbank, keine Abhängigkeit zu Keycloak oder Monitoring. Es zieht nur das Volume `/data` um.

### Ist-Stand auf captain-kube (erhoben 2026-12-15)

| | minecraft | minecraft-mittelerde |
| --- | --- | --- |
| Image | `itzg/minecraft-server:latest` | `itzg/minecraft-server:java21` |
| `/data` (PVC 10 Gi) | 387 MB (Welt 64 MB, Rest Server-Jars/Libraries) | 2,8 GB (Welt 1,6 GB, Packs 470 MB, Mods 437 MB, Config 116 MB) |
| Speicher (gemessen) | ca. 1,7 GiB | ca. 6 GiB (Heap 6144M) |
| Letzter Login | 12.12.2026 | in den letzten ~40 Log-Tagen keiner gefunden |
| Erreichbarkeit | `Service` `LoadBalancer` mit `externalIPs: 46.4.68.185`, Port 25565 | dito, Port 25566 (`SERVER_PORT=25566` auch im Container) |
| `server.properties` | `white-list=false`, `enable-rcon=false`, `level-name=world` | dito |

### Entscheidungen

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Erreichbarkeit | **Zwei TCP-Entrypoints in Traefik** (`minecraft` 25565, `mc-mittelerde` 25566) am bestehenden LB `port-royal`, Routing per `IngressRouteTCP` mit `HostSNI(*)` in den Minecraft-Namespaces. Im karibik-Overlay `serviceType: ClusterIP`, `externalIPs: []`. | Ein `Service` vom Typ `LoadBalancer` würde der hccm mit einem **eigenen Hetzner-LB** beantworten (Kosten, eigene IP). Über Traefik kommen beide Ports ohne Zusatzkosten auf `2.31.111.21`. Nachteil: Der Server sieht als Client-IP Traefik (IP-Bans wirken nicht); bei `white-list=false` und Online-Mode vertretbar. |
| Traefik-Änderung | Neue `ports` im karibik-Overlay (`patch-traefik.yaml`) und eine karibik-eigene Policy `allow-ingress-from-world-to-traefik-minecraft` (25565/25566). | Die Base-Policy öffnet nur 8000/8443. Der DaemonSet rollt dabei einmal durch (kurz, je Node), der hccm ergänzt die beiden Ports am LB. |
| Cilium | default-deny, Traefik → Pod (25565 bzw. 25566), Egress `world` 80/443 (Mojang-Login, Server-Jars, Downloads aus dem Space `paf-minecraft`). | Viele wechselnde Hosts, FQDN-Listen lohnen nicht. |
| Base | unverändert | captain-kube bekommt kein Helm-Upgrade. |
| Test-Rollout | Vanilla startet auf karibik mit neuer PVC; `downloadWorldUrl` lädt dabei den alten Weltstand aus dem Space. Test: im Client `2.31.111.21:25565` verbinden. Mittelerde bleibt auf 0 (nur PVC, Service, Route); bei Bedarf kurz auf 1 für einen Test auf `:25566`. | Prüft Ports, LB, Policies und Downloads, bevor die echten Welten kopiert werden. |
| Datentransfer | Im Fenster: Server auf captain-kube stoppen (`flux suspend`, `replicas 0`), dann per Hilfs-Pod `tar` von `/data` über den Mac (gleichzeitig lokales Backup) in die karibik-PVC (Server dort vorher auf 0). | 3,2 GB zusammen; die Übertragung über den Mac dauert je nach Upload einige Minuten, liefert aber das lokale Backup mit. |
| DNS | `mittelerde.hummli.de` (A + SRV `_minecraft._tcp` auf 25566) → `2.31.111.21`, von Manuel umgestellt. `mc.hummli.de` zeigt noch auf captain-kube (Vanilla aus). | Eigener A-Record, Wildcards nicht angefasst. |
| Betrieb | **Mittelerde läuft, Vanilla ist aus** (Entscheidung Manuel, 2026-12-16). Beide Welten liegen in ihren PVCs; Einschalten/Abschalten über `replicaCount` im jeweiligen karibik-Patch. | Vanilla wird nicht mehr gebraucht, bleibt aber mit aktuellem Stand startbar. |
| Alte Instanz | Nach dem Cutover `replicaCount: 0` im captain-kube-Overlay, PVC bleibt bis Phase 4. | Rückfallebene. |

### Aufbau (Test-Rollout)

| Datei | Inhalt |
| --- | --- |
| [karibik/traefik/patch-traefik.yaml](../../infrastructure/karibik/traefik/patch-traefik.yaml) | `ports.minecraft` und `ports.mc-mittelerde` |
| [karibik/traefik/networkPolicy-minecraft.yaml](../../infrastructure/karibik/traefik/networkPolicy-minecraft.yaml) | world/cluster → Traefik 25565/25566 |
| [karibik/minecraft/](../../infrastructure/karibik/minecraft/), [karibik/minecraft-mittelerde/](../../infrastructure/karibik/minecraft-mittelerde/) | Overlay mit Patch `serviceType: ClusterIP`, Unterordner `policies/` (IngressRouteTCP, CiliumNetworkPolicies, default-deny) |
| [clusters/karibik/infrastructure.yaml](../../clusters/karibik/infrastructure.yaml) | Kustomizations `minecraft`, `minecraft-mittelerde` (dependsOn longhorn, traefik; Timeout 15m für den ersten Download) |

### Cutover (pro Server, ca. 10–20 Minuten)

1. captain-kube: `flux suspend hr minecraft -n <ns>`, Deployment auf 0.
2. karibik: Kustomization + HelmRelease suspenden, Deployment auf 0.
3. Hilfs-Pod auf captain-kube (PVC `minecraft-datadir`) → `tar` nach `~/Backups/minecraft-cutover-<datum>/<ns>-data.tar`;
   Hilfs-Pod auf karibik → `/data` leeren (außer `lost+found`), `tar` entpacken.
4. karibik resumen, Deployment auf 1 (nur Vanilla; Mittelerde bleibt auf 0); Log auf `Done (…)! For help, type "help"` prüfen, im Client verbinden.
5. DNS (Manuel) auf `2.31.111.21`.
6. Commit: captain-kube-Overlay `replicaCount: 0`, HelmRelease dort resumen.

---

## 4m. Keycloak `id.hummler.com` mit Crossplane (eingerichtet 2026-12-16)

Neues Keycloak statt Migration des alten (`auth.kube.hummler.com` auf captain-kube bleibt, bis dtrack,
oauth2-proxy und Grafana umgezogen sind). Design: [2026-12-16-keycloak-id-crossplane-design.md](../superpowers/specs/2026-12-16-keycloak-id-crossplane-design.md).

| Flux-Kustomization | Pfad | Inhalt |
| --- | --- | --- |
| `crossplane` | `infrastructure/karibik/crossplane` (Base `base/apps/crossplane`) | Crossplane-Core 2.x, Namespace `crossplane-system` |
| `crossplane-providers` | `infrastructure/karibik/crossplane-providers` | `Provider` provider-keycloak 3.x + `DeploymentRuntimeConfig`, Egress zu Keycloak |
| `keycloak-id` | `infrastructure/karibik/keycloak-id` | `Keycloak`-CR `id`, Ingress `id.hummler.com`, DB `keycloak-id`, Secret `id-admin` |
| `keycloak-id-config` | `infrastructure/karibik/keycloak-id-config` | `ProviderConfig` `keycloak-id`, Realm `hummler`, Admin-User `hummli` |

- **Zugang von Crossplane:** Service-Account-Client `crossplane` im master-Realm (`bootstrapAdmin.service`,
  Secret `id-admin`); derselbe Wert als JSON in `keycloak-id-config/provider-secret-encrypted.yaml`, URL intern
  `http://id-service.keycloak:8080`.
- **Admin-Login:** `https://id.hummler.com/admin/`, User `hummli`. Initialpasswort lesen mit
  `sops --config infrastructure/karibik/.sops.yaml -d infrastructure/karibik/keycloak-id-config/admin-user-secrets-encrypted.yaml`,
  beim ersten Login wird ein neues verlangt. Crossplane setzt das Passwort nur beim Anlegen.
- **Weitere Objekte ergänzen** (Client, Gruppe, Rolle, Identity-Provider): Ressource aus
  `*.keycloak.m.crossplane.io` in `keycloak-id-config`, `providerConfigRef: {kind: ProviderConfig, name: keycloak-id}`,
  Realm per `realmIdRef: {name: hummler}`. Schema: `kubectl explain <ressource>.<gruppe>.spec.forProvider --recursive`.
  Vorher `kubectl apply --dry-run=server` gegen karibik.
- **Nur verwaltete Objekte:** Crossplane ändert nur, wofür es eine Ressource gibt. Was in der Konsole angelegt
  wird (z. B. weitere User), bleibt unangetastet; Änderungen an verwalteten Objekten setzt der Provider zurück.
- **Löschschutz:** Realm und Admin-User mit `managementPolicies` ohne `Delete` – Entfernen aus dem Repo löst nur
  die Verwaltung. Rollen-Zuweisung `Roles` mit `exhaustive: false`.
- **Status:** `kubectl -n keycloak-id-config get managed` (Spalten SYNCED/READY); Fehler in den Conditions der
  Ressource oder im Log des Provider-Pods in `crossplane-system`.
- **Temporäre Admins:** Der Operator legt beim ersten Start zusätzlich den User `temp-admin` an (Log
  „Created temporary admin user“); nach erfolgreichem Login als `hummli` in der Konsole löschen.
- **Login-Theme `hummler` (2026-12-21):** gebaut mit Keycloakify im öffentlichen Repo
  [gitlab.com/Hummli/keycloak-theme](https://gitlab.com/Hummli/keycloak-theme) (Gruppe `hummler-gbr` ist privat,
  dort wäre ein Pull-Secret nötig gewesen). Die CI baut das Theme-JAR und ein Image
  `registry.gitlab.com/hummli/keycloak-theme:<Keycloak-Version>-<Commit>` = offizielles Keycloak + JAR in
  `/opt/keycloak/providers`. Der `Keycloak`-CR `id` setzt `spec.image` darauf und `startOptimized: false`; der Realm
  `hummler` setzt `loginTheme: hummler`. Farben/Logo ändern: `src/login/main.css` und `src/login/assets/` im
  Theme-Repo, dann neuen Tag hier eintragen. **Achtung bei Operator-Updates:** Mit eigenem `spec.image` zieht der
  Operator die Keycloak-Version nicht mehr mit – erst `KEYCLOAK_VERSION` im Theme-Repo anheben, Image bauen lassen,
  dann Operator und Tag zusammen umstellen. Der master-Realm (Admin-Konsole) behält das Standard-Theme.

## 4n. Dependency-Track, oauth2-proxy und Grafana auf `id.hummler.com` (Phase 2/3, Design 2026-12-16)

> **Stand 2026-12-17: dtrack umgezogen** (Cutover 2026-12-16, Zählwerte identisch: 19 Projekte, 4439 Komponenten,
> 2 API-Keys, 4 Teams, 444546 Schwachstellen; `keys/` byte-identisch; Backup unter `~/Backups/dtrack-cutover-2026-12-16/`).
> Erreichbar unter `dtrack.hummler.com`, `dtrack.kube.hummler.com` entfällt. `dtrack.hopps.cloud`/`dtrack.hopps.app`
> kommen mit dem hopps-Umzug (Manuel 2026-12-17), bis dahin ist dtrack dort nicht erreichbar. captain-kube: `replicaCount: 0`.
> oauth2-proxy läuft, Login als `hummli` geprüft.
>
> **2026-12-17: altes Keycloak abgeschaltet** (Manuel). Auf captain-kube stehen Keycloak, oauth2-proxy und das alte
> Monitoring (kube-prometheus-stack, loki-stack) per `patch-replicas.yaml` auf 0; Zalando-DB `keycloak`, Secrets und
> PVCs bleiben bis Phase 4. Backup: `~/Backups/keycloak/keycloak-captain-kube-2026-12-17/` (`pg_dump -Fc` + SQL).
> Das Bitnami-Image liegt nur im Node-Cache; ein Wiederanlauf klappt nur, solange es dort ist. Am Realm `hopps`
> hing zuletzt noch ein Client `hopps` (public, Root `https://hopps.app`), vermutlich ungenutzt. Ziel: Nichts hängt mehr am alten Keycloak
> (`auth.kube.hummler.com`, Realm `hopps`), danach kann es abgeschaltet werden. hopps kommt zum Schluss und ist
> nicht Teil dieses Abschnitts.

### Ist-Stand auf captain-kube (erhoben 2026-12-16)

| | captain-kube | karibik (Ziel) |
| --- | --- | --- |
| dtrack | Chart `dependency-track` 1.7.0, apiserver 4.14.6, Zalando-DB `dtrack` **2,2 GB**, 19 Projekte, 2 API-Keys (hopps-CI, letzter BOM-Upload 14.12.2026), PVC 5 Gi (4,2 GB NVD-Spiegel, `keys/` mit `secret.key`) | gleiche Base, CNPG-DB `dtrack` (leer, seit Phase 1), PVC 10 Gi |
| dtrack-Hosts | `dtrack.kube.hummler.com`, `dtrack.hopps.cloud`, `dtrack.hopps.app` | Haupt-Host `dtrack.hummler.com`; hopps-Hosts nach DNS-Umstellung |
| dtrack-Login | Client `dtrack` (public), Gruppen-Claim `groups`, Mapping `dtrack_admins` → Administrators, `dtrack_users` → Portfolio Managers; 5 OIDC-User (GitHub-Login) | Client `dtrack` im Realm `hummler`; **vorerst nur Manuel** (User `hummli` im Realm `hummler`, Gruppe `dtrack_admins`), kein GitHub-Login (Entscheidung Manuel 2026-12-16) |
| oauth2-proxy | `auth-proxy.kube.hummler.com`, Client `oauth2-proxy`, jeder User aus Realm `hopps` | `auth-proxy.karibik.hummler.com`, nur Gruppe `kube-admins` |
| Admin-Tools | Longhorn, Traefik, Hubble, Prometheus, Alertmanager, pg-ui hinter Middleware `oauth-forwardauth-service` (`allowed_group=traefik-dashboard` – die Gruppe gab es im Realm nie) | Longhorn-UI, Traefik-Dashboard unter `*.karibik.hummler.com` (Manuel 2026-12-16), karibik-Patch `allowed_group=kube-admins`; pg-ui entfällt (Zalando nicht auf karibik), Hubble-UI unter `hubble.karibik.hummler.com` (Abschnitt 4o) |
| Grafana | kube-prometheus-stack 67.5.0, Client `grafana`, niemand hat eine Grafana-Rolle, keine PVC; Alertmanager-Receiver `null` | wird nicht umgezogen: Monitoring auf karibik neu aufgebaut (Abschnitt 4o); Grafana auf captain-kube fällt mit dem alten Keycloak weg |

### Entscheidungen

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Keycloak-Objekte | Gruppen `kube-admins`, `dtrack_admins`, `dtrack_users`, Clients `oauth2-proxy` (confidential, PKCE, Mapper `aud` + `groups`) und `dtrack` (public, Mapper `groups`), User `hummli` im Realm `hummler` – alles Crossplane in `keycloak-id-config` | Vorgabe aus 4m. Der Admin `hummli` im master-Realm taugt nicht als App-Login, Apps hängen am Realm `hummler`. |
| Client-Secret oauth2-proxy | Zufallswert, SOPS-verschlüsselt doppelt: `keycloak-id-config/client-secrets-encrypted.yaml` (Crossplane setzt ihn in Keycloak) und `oauth2-proxy/secrets/oauth2-proxy-secret-encrypted.env` | Namespaced Managed Resources schreiben Connection-Secrets nur in ihren eigenen Namespace. |
| oauth2-proxy | Base `base/apps/oauth2-proxy` unverändert, eigenes karibik-Overlay mit eigener `oauth2_proxy.cfg` (`allowed_groups=["kube-admins"]`, Cookie-Domain `.karibik.hummler.com`, `cookie_samesite=lax`), neue Cookie- und Redis-Secrets | captain-kube bleibt unverändert. `lax`, weil der Rücksprung von Keycloak ein Cross-Site-Request ist. |
| dtrack-Policies | Nur im karibik-Overlay: default-deny, allow-acme, Traefik → 8080, API-Server → CNPG 5432, → world 80/443 und → Traefik-Pods 8443 | Viele wechselnde Quellen (NVD, GHSA, OSV, Repositories). `id.hummler.com` zeigt auf die LB-IP mit `ipMode: VIP`; Cilium leitet das direkt auf die Traefik-Pods, `world` greift dafür nicht (im Test-Rollout aufgefallen: OIDC-Discovery lief in den Timeout). |
| dtrack-Daten | Beim Cutover `pg_dump -Fc` aus Zalando nach CNPG (wie Vaultwarden, nur `public`-Objekte), dazu `keys/` aus der PVC (ohne `secret.key` sind gespeicherte Secrets wie API-Tokens der Integrationen nicht mehr lesbar). NVD-Spiegel und Index baut dtrack selbst neu. | 2,2 GB DB, CI-API-Keys und Projekthistorie bleiben erhalten. |
| dtrack-OIDC-User | Nach dem Restore `UPDATE "OIDCUSER" SET "SUBJECT_IDENTIFIER" = NULL;` | dtrack bindet OIDC-User an den `sub`-Claim; im neuen Realm haben alle User neue IDs. |
| hopps-Hosts | Ingress `dtrack-dependency-track-cloud` im karibik-Overlay gelöscht, bis Manuel `dtrack.hopps.cloud`/`dtrack.hopps.app` per eigenem A-Record auf `2.31.111.21` gestellt hat | HTTP-01 scheitert, solange DNS auf captain-kube zeigt. |

### Schritt 1 – Test-Rollout (Commit 1)

| Datei | Inhalt |
| --- | --- |
| `karibik/keycloak-id-config/groups.yaml`, `hummler-user*.yaml`, `client-*.yaml`, `client-secrets-encrypted.yaml` | Gruppen, User `hummli` (Realm `hummler`, Initialpasswort temporär), Clients |
| `karibik/oauth2-proxy/` | Overlay, `secrets/oauth2_proxy.cfg`, Secrets |
| `karibik/traefik/patch-oauth-middleware.yaml` | `allowed_group=kube-admins` |
| `karibik/dtrack/` | Overlay, Patch (Host, OIDC, CNPG, PVC 10 Gi), Policies |
| `clusters/karibik/infrastructure.yaml` | Kustomizations `oauth2-proxy`, `dtrack`; Health-Checks für die Clients |

Prüfen: `kubectl --context karibik -n keycloak-id-config get managed`, `flux --context karibik get ks oauth2-proxy dtrack`,
`https://longhorn.karibik.hummler.com` → Login bei `id.hummler.com` als `hummli` (Initialpasswort:
`sops --config infrastructure/karibik/.sops.yaml -d infrastructure/karibik/keycloak-id-config/hummler-user-secrets-encrypted.yaml`),
`https://dtrack.hummler.com` → Login, leere Instanz (dtrack legt das Schema an und beginnt mit dem NVD-Spiegel).

### Schritt 2 – Wartungsfenster dtrack (nach OK von Manuel)

1. Backups lokal nach `~/Backups/dtrack-cutover-<datum>/`: `pg_dump -Fc` der Zalando-DB, `tar` von `/data/.dependency-track/keys`.
2. captain-kube: `flux suspend hr dtrack -n dtrack`, API-Server und Frontend auf 0.
3. karibik: Kustomization/HelmRelease suspenden, API-Server auf 0; `DROP SCHEMA public CASCADE; CREATE SCHEMA public AUTHORIZATION dtrack;`,
   `pg_restore --no-owner --role=dtrack -L <nur public>`; Zählwerte (`PROJECT`, `COMPONENT`, `APIKEY`) vergleichen; `SUBJECT_IDENTIFIER` leeren.
4. `keys/` per Hilfs-Pod (UID 1000) in die PVC, karibik resumen, Login als `hummli` prüfen (Team Administrators).
5. DNS (Manuel): A-Records `dtrack.hopps.cloud`, `dtrack.hopps.app` → `2.31.111.21`.
6. Commit 2: Lösch-Patch des hopps-Ingress entfernen; captain-kube-Overlay dtrack auf 0.

Rollback bis Schritt 5: captain-kube wieder hochskalieren.

## 4o. Monitoring – neu aufgebaut (Design und Entscheidungen 2026-12-16)

Auf captain-kube lief kube-prometheus-stack 67.5.0 mit Grafana, aber ohne eigene Dashboards, ohne
Grafana-Rollen und mit Alertmanager-Receiver `null`: es hat nie jemand etwas erfahren. karibik bekommt
deshalb ein von Grund auf neues Monitoring statt eines Umzugs. Das alte Setup auf captain-kube bleibt
unangetastet und fällt mit dem Cluster weg.

### Entscheidungen (Manuel 2026-12-16)

| Thema | Entscheidung |
|---|---|
| Metriken | kube-prometheus-stack 96.4.0 (Prometheus, Alertmanager, Grafana, node-exporter, kube-state-metrics), 30 Tage / max. 45 GB |
| Logs | Loki 7.7.0 als SingleBinary (Dateisystem), 14 Tage, Sammler Grafana Alloy (DaemonSet). Promtail und loki-stack sind end-of-life |
| Alarm-Kanal | Telegram über einen **eigenen** Bot (nicht den von Hermes) in einem eigenen Chat |
| Totmannschalter | healthchecks.io: Alertmanager pingt jede Minute mit dem `Watchdog`-Alarm; bleibt der Ping aus, warnt healthchecks.io von außen |
| Alarme | nur kuratierte Regeln mit `notify=telegram` (`monitoring/prometheus-rules.yaml`) plus eine kleine Auswahl der Chart-Regeln (Route in der HelmRelease); der Rest nur im UI |
| Zugang | Grafana `grafana.karibik.hummler.com` mit Login über id.hummler.com, nur Gruppe `kube-admins` (wird Grafana-Admin); Prometheus, Alertmanager, Hubble-UI hinter oauth2-proxy (`kube-admins`) |
| Hubble | Relay + UI unter `hubble.karibik.hummler.com`, Hubble-Metriken (dns, drop, tcp, flow, icmp, port-distribution) und Cilium-Agent/Operator-Metriken nach Prometheus |
| PG-UI | entfällt: die postgres-operator-ui kennt nur Zalando, karibik nutzt CNPG. Zustand der CNPG-Cluster im Grafana-Dashboard „CloudNativePG" |
| Platzierung | alles mit Zustand fest auf `barbossa-kube` (gibbs-kube ist beim RAM knapp); node-exporter und Alloy als DaemonSet auf beiden Nodes |
| Speicher | StorageClass `longhorn-monitoring`: 1 Replik, `dataLocality: strict-local`, kein Backup (Daten sind wegwerfbar) |

Erwarteter Bedarf: ca. 3–4 GiB RAM und 80 GiB Platte auf barbossa-kube.

### Aufbau

```
infrastructure/karibik/monitoring/
  helm-release-kube-prometheus-stack.yaml  # Prometheus, Alertmanager (Routen, Telegram-Template), Grafana (OIDC, Dashboards)
  helm-release-loki.yaml / -alloy.yaml     # Logs
  prometheus-rules.yaml                    # kuratierte Alarme: Nodes, Longhorn, CNPG, Zertifikate, Flux
  serviceMonitor-flux-operator.yaml        # flux_resource_info (Ready-Status aller Flux-Ressourcen)
  ciliumClusterwideNetworkPolicy.yaml      # Prometheus darf jeden Pod scrapen (enableDefaultDeny=false)
  policies/                                # default-deny + Ausnahmen im Namespace monitoring
  dashboards/flux.json                     # eigenes Dashboard; Community-Dashboards per gnetId in der HelmRelease
  secrets/grafana-encrypted.yaml           # Grafana-Notzugang admin + OIDC-Client-Secret
  secrets/alertmanager-receivers-encrypted.yaml  # Telegram-Token, Chat-ID, healthchecks-URL (PLATZHALTER)
infrastructure/karibik/keycloak-id-config/client-grafana.yaml (+ client-secret-grafana-encrypted.yaml)
infrastructure/karibik/cilium/helm-release.yaml   # Hubble Relay/UI, Metriken, Dashboards
infrastructure/karibik/prometheus-operator-crds/  # CRDs auf 33.0.2 (passend zu Operator v0.95.2)
```

Netzwerk: Statt in jedem App-Namespace eine Ausnahme für Prometheus zu pflegen, erlaubt die
`CiliumClusterwideNetworkPolicy allow-ingress-from-prometheus` den Zugriff von Prometheus auf alle Pods.
Mit `enableDefaultDeny: false` schaltet sie bei Namespaces ohne eigene Policies (longhorn-system,
cert-manager, cilium, flux-system …) **kein** default-deny ein.

Dashboards in Grafana: Ordner „Plattform" (CloudNativePG, Longhorn, Traefik, cert-manager, Flux),
„Cilium" (Agent, Operator, Hubble aus dem Cilium-Chart) und die Kubernetes-/Node-Dashboards des Charts.
Logs: Grafana → Explore → Datenquelle „Loki", z. B. `{namespace="hermes"}`.

### Schritt 1 – Telegram-Bot und healthchecks.io (Manuel, vor dem ersten echten Alarm)

1. Bei [@BotFather](https://t.me/BotFather) `/newbot` (z. B. „karibik-alerts"), Token notieren.
2. Den Bot in eine neue Gruppe „karibik Alarme" einladen (oder ihm direkt schreiben) und eine Nachricht
   schicken. Chat-ID auslesen: `curl -s https://api.telegram.org/bot<TOKEN>/getUpdates` → `chat.id`
   (Gruppen haben eine negative ID).
3. Bei healthchecks.io einen Check anlegen: Period 1 Minute, Grace 10 Minuten, Benachrichtigung z. B. per
   E-Mail oder Telegram-Integration. Ping-URL notieren (`https://hc-ping.com/<uuid>`).
4. Werte eintragen und pushen:
   ```bash
   sops --config infrastructure/karibik/.sops.yaml infrastructure/karibik/monitoring/secrets/alertmanager-receivers-encrypted.yaml
   ```
   Alertmanager liest die Dateien bei jedem Versand neu; ein Neustart ist nicht nötig, sobald Flux das
   Secret aktualisiert hat (kubelet synchronisiert gemountete Secrets nach ~1 Minute).

Bis dahin stehen Platzhalter drin: Der Alertmanager läuft, meldet beim Versand aber Fehler
(`AlertmanagerFailedToSendAlerts`, sichtbar im UI).

### Schritt 2 – Rollout und Prüfung

```bash
flux --context karibik get kustomizations monitoring cilium keycloak-id-config prometheus-operator-crds
kubectl --context karibik -n monitoring get pods,pvc -o wide        # alles auf barbossa-kube, PVCs Bound
kubectl --context karibik -n cilium get pods -l k8s-app=hubble-relay
```

- `https://grafana.karibik.hummler.com` → Weiterleitung zu id.hummler.com, danach Admin. Notzugang:
  `/login?disableAutoLogin`, Passwort per `sops -d infrastructure/karibik/monitoring/secrets/grafana-encrypted.yaml`.
- `https://prometheus.karibik.hummler.com/targets`: alle Targets `UP`. Ein `DOWN` mit Timeout deutet auf
  eine Netzwerk-Policy hin → in Hubble nach Drops von `monitoring/prometheus-kube-prometheus-stack-prometheus-0` suchen.
- `https://alertmanager.karibik.hummler.com`: `Watchdog` aktiv; healthchecks.io zeigt „up".
- Testalarm nach Telegram:
  ```bash
  kubectl --context karibik -n monitoring exec alertmanager-kube-prometheus-stack-alertmanager-0 -- \
    amtool alert add Testalarm notify=telegram severity=warning --annotation=summary="Test von karibik" \
    --alertmanager.url=http://localhost:9093
  ```
- `https://hubble.karibik.hummler.com`: Namespace wählen, Flows erscheinen.

### Stolpersteine

- **Cilium-Rollout:** Die geänderten Cilium-Values rollen den cilium-DaemonSet einmal neu aus (kurzer
  Netzwerk-Hänger pro Node möglich). Bewusst so entschieden (Manuel 2026-12-16).
- **Flux-Substitution:** Alloy-Config (`$1`), Prometheus-Regeln und das Flux-Dashboard tragen
  `kustomize.toolkit.fluxcd.io/substitute: disabled`. In der kube-prometheus-stack-HelmRelease wird
  `${DOMAIN}` ersetzt, deshalb dort keine weiteren `${…}`.
- **controller-manager/scheduler/etcd** werden nicht gescrapt (kubeadm bindet sie an 127.0.0.1), ihre
  Standardregeln sind aus. kube-proxy gibt es nicht (Cilium ersetzt ihn).
- **Speicher wächst:** Prometheus begrenzt sich selbst auf 45 GB (`retentionSize`), Loki auf 14 Tage.
  Für mehr Platz die PVC in der HelmRelease vergrößern (Longhorn erweitert online).

## 4p. abi-ergebnisse – statische Seite hinter Basic Auth (eingerichtet 2026-12-22)

Private Abi-Treffen-Ergebnisseite (`gitlab.com/Hummli/abi-ergebnisse`) unter
`abi.hummler.com`, nur mit Basic Auth erreichbar.

**Serving:** Die Seite (HTML/JS + ~14 MB Fotos) ist zu groß für eine ConfigMap
(etcd-1-MB-Limit). Statt dessen baut die **GitLab-CI** des App-Repos per Kaniko ein
winziges `nginx-unprivileged`-Image (`Dockerfile` + `.gitlab-ci.yml`) und pusht es in
die Projekt-Registry `registry.gitlab.com/hummli/abi-ergebnisse`. Die Fotos sind ins
Image gebacken (offline-fest, keine Google-Fotos-Links mehr zur Laufzeit).

**Cluster (`infrastructure/karibik/abi-ergebnisse` + base `apps/abi-ergebnisse`):**
- Deployment (1 Replica, Image `:latest`, `imagePullPolicy: Always`), Service, Ingress
  (`ingressClassName: traefik`, cert-manager `letsencrypt-prod`, TLS `abi-ergebnisse-tls`).
- Basic Auth über Traefik-`Middleware` `abi-basic-auth` (Ingress-Annotation
  `traefik.ingress.kubernetes.io/router.middlewares: abi-ergebnisse-abi-basic-auth@kubernetescrd`).
- SOPS-Secrets (`secrets-encrypted.yaml`): `abi-basic-auth` (htpasswd, Key `users`) und
  `registry-pull` (`dockerconfigjson` aus einem GitLab Deploy-Token mit `read_registry`).
- Namespace Pod-Security `restricted`; nginx-unprivileged erfüllt das (non-root, Port 8080).
- Orchestrierung in `clusters/karibik/infrastructure.yaml`: `dependsOn: [traefik, cluster-issuer]`.

**Zugangsdaten / Token:**
- Basic-Auth-htpasswd neu setzen: `htpasswd -nbB <user> <pass>` → Zeile als Key `users`
  per `sops infrastructure/karibik/abi-ergebnisse/secrets-encrypted.yaml` eintragen.
- Registry-Pull: GitLab Deploy-Token (Scope `read_registry`) im App-Projekt, als
  `.dockerconfigjson` für `registry.gitlab.com` ins selbe SOPS-Secret.

**Inhalt aktualisieren:** Im App-Repo ändern → Push auf `main` → CI baut neues `:latest` →
da der Tag gleich bleibt, triggert Flux nicht automatisch: `kubectl -n abi-ergebnisse
rollout restart deploy/abi-ergebnisse` zieht das neue Bild.

## 4q. mail-mcp – Postfach bei All-Inkl für claude.ai (vorbereitet 2026-12-31)

claude.ai (Web, Desktop, Mobil) erreicht ein IMAP-Postfach als **Custom Connector** unter
`https://mail-mcp.hummler.com/mcp`: Ordner auflisten, suchen, lesen, **Entwürfe anlegen**. Senden, Löschen, Verschieben
und „als gelesen markieren“ gibt es nicht. Anmeldung wie beim Hindsight-Connector (4g „claude.ai im Web“).

| Thema | Entscheidung | Begründung |
| ----- | ------------ | ---------- |
| Server | Eigenes Skript `base/apps/mail-mcp/app/mail_mcp.py`, nur Python-Standardbibliothek, als ConfigMap in `python:3.15-alpine` | Kein fertiger Server passte: `nikolausm/imap-mcp-server` spricht nur stdio (Brücke und eigenes Image nötig), `q23/mailbox-mcp` kann keine Entwürfe, bei `cldt-fr/imap-mcp` ist Senden fest eingebaut und es braucht Postgres und Clerk. |
| Kein Senden | Dreifach: kein SMTP-Code, Ordner werden nur schreibgeschützt geöffnet (`EXAMINE`), einziger Schreibbefehl ist `APPEND` in den Entwurfsordner; Cilium lässt nur `*.kasserver.com:993` zu, die SMTP-Ports sind zu | Auch eine Mail mit eingeschleusten Anweisungen kann über diesen Server nichts verschicken. |
| Anmeldung | OAuth über `id.hummler.com`, Client `claude-mail`, Gruppe `mail-mcp` (Mitglied `hummli`); oauth2-proxy im selben Pod prüft Aussteller, `aud` und Gruppe | Der MCP-Server lauscht nur auf `127.0.0.1`, an ihn kommt man nur durch den Proxy. |

**Einrichten (einmalig):**

1. Zugang eintragen (Werte wie in `imap-account.env.example`), am besten vor dem Merge:
   `sops infrastructure/karibik/mail-mcp/imap-account-encrypted.env`
2. Nach dem Ausrollen das Client-Secret lesen:
   `sops -d infrastructure/karibik/mail-mcp/mail-mcp-encrypted.env | grep client-secret`
3. claude.ai → Einstellungen → Connectors → „Custom Connector hinzufügen“: URL `https://mail-mcp.hummler.com/mcp`
   (ohne `/` am Ende), OAuth Client ID `claude-mail` und das Secret. „Verbinden“ → Login als `hummli`.

**Prüfen:**

```bash
curl -s https://mail-mcp.hummler.com/.well-known/oauth-protected-resource/mcp               # JSON
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://mail-mcp.hummler.com/mcp            # 401
kubectl -n mail-mcp logs deploy/mail-mcp -c oauth2-proxy --tail=50                          # Auth-Fehler mit Grund
python3 -m unittest discover -s infrastructure/base/apps/mail-mcp/app                       # Tests des Skripts
```

**Stolpersteine:**

- **„Anmeldung am Postfach abgelehnt“** → Benutzername oder Passwort in `imap-account-encrypted.env`. Nach einer Änderung
  startet der Pod von selbst neu (Secret-Name mit Hash).
- **„Mailserver … nicht erreichbar“** → `IMAP_HOST` muss `<KAS-Login>.kasserver.com` sein. Eine eigene Domain blockt Cilium,
  und das Zertifikat würde nicht passen.
- **Entwurf landet im falschen Ordner** → `IMAP_DRAFTS_FOLDER` setzen (Name wie in `list_folders`).
- **Eingeschleuste Anweisungen in Mails:** Der Server verhindert nur das Senden über sich selbst. Sind im selben Chat andere
  Connectoren aktiv, die etwas nach außen schreiben können, deren Aufrufe einzeln bestätigen.
- Anhänge zeigt der Server mit Name und Größe an, den Inhalt liefert er nicht.

## 4r. Pro Makler – Produktivumgebung `promakler.hummler.com` (eingerichtet 2026-12-31)

Muster wie die Dev-Umgebung (`clusters/karibik/pro-makler.yaml`): die Manifeste liegen im GitLab-Repo
`hummler-gbr/pro-makler`, hier nur die Plattformseite. Details (Hochstufen, Secrets, Ersteinrichtung): dort
`deployment/README.md`, Abschnitt „Produktion“.

| Teil | Ort | Flux-Kustomization |
|---|---|---|
| Namespace `promakler-prod`, DB-Secrets `promakler-prod-db` / `promakler-prod-keycloak-db` (Namespace keycloak) | `infrastructure/karibik/promakler-prod` | `promakler-prod-platform` |
| DB-Rollen/Datenbanken `promakler-prod`, `promakler-prod-keycloak` | `infrastructure/karibik/cloudnative-pg-cluster` (Barman-Backup) | `cloudnative-pg-cluster` |
| Keycloak-Instanz `promakler-prod` (`auth.promakler.hummler.com`) | pro-makler-Repo `deployment/prod/keycloak` | `promakler-prod-keycloak` |
| App (`promakler.hummler.com`) | pro-makler-Repo `deployment/prod/app` | `promakler-prod` |

Quelle ist dieselbe GitRepository `pro-makler` (Branch main, nur `/deployment`). Produktion folgt trotzdem nicht jedem
Push: der CI-Job `deploy:tag` schreibt nur `deployment/app` (Dev), den Tag in `deployment/prod/app` stuft man bewusst hoch.
DNS: der All-Inkl-Wildcard `*.hummler.com` zeigt schon auf den Traefik-LB.

```bash
flux --context karibik get kustomizations promakler-prod-platform promakler-prod-keycloak promakler-prod
kubectl --context karibik -n promakler-prod get pods,ingress,certificate
```

## 5. Rezept: weitere App nach karibik holen (Phase 1-3)

Für jede App denselben Ablauf (vgl. [CLAUDE.md](../../CLAUDE.md) „Adding a New Application"):

1. `infrastructure/karibik/<app>/kustomization.yaml` → `resources: [../../base/apps/<app>]`
   (+ ggf. karibik-Patch / verschlüsselte Secrets).
2. Falls neue Werte nötig: Keys in `configs/secret-encrypted.env` ergänzen (neu verschlüsseln).
3. Block in `clusters/karibik/infrastructure.yaml` mit korrektem `dependsOn`, `healthChecks`,
   `decryption` (falls SOPS) und `postBuild.substituteFrom`.
4. Commit/Push → Flux reconciled → prüfen → **Daten migrieren** → **DNS umbiegen** → auf
   captain-kube abschalten.

## 6. Was GitOps NICHT macht

- **Daten**: Longhorn-PVs, Postgres-/MariaDB-Inhalte, MinIO-Buckets müssen aktiv kopiert
  werden (DB-Dumps, `mc mirror`, Longhorn-Backups). Flux legt nur Manifeste an, keine Daten.
- **DNS-Cutover**: App-Hostnames pro App vom captain-kube-Endpoint auf den karibik-LB
  (`2.31.111.21` / „port-royal") umziehen – das ist der eigentliche „Umzug".

## Weiterführende Dokumentation

- [Node-Setup (Hetzner)](node-setup-hetzner.md) – Node-Grundinstallation (endet bei §14 Flux-Operator).
- [Firewall-Konzept (Hetzner)](firewall-hetzner.md) – Host-Firewall pro Node.
- [configs/README.md](../../infrastructure/karibik/configs/README.md) – SOPS/cluster-secrets im Detail.
