# hopps von captain-kube nach karibik umziehen

Stand: 2026-12-17, **Entwurf zur Abstimmung mit Manuel.** Manuel hat am 2026-12-17 entschieden: dev und demo ziehen
jetzt zuerst um, prod zum Schluss, wenn dev/demo geklappt haben; Backups gleich mit einrichten; das hopps-Repo bleibt
unverändert, nichts wird manuell nach karibik kopiert (außer den Datenbankinhalten per Dump/Restore). DNS stellt Manuel
bei Hetzner um. Zugang `hopps-external-user` für die hopps-Kollegen auch auf karibik.
Grundlage: Manifeste in `hopps-app/hopps.cloud` (Stand `origin/main` 2026-12-12) und eine rein lesende
Bestandsaufnahme beider Cluster am 2026-12-17 (DNS, CNPG, Keycloak, Flux, Ressourcen).

## 1. Absicht

hopps (prod, dev, demo und die Landingpage `hopps.app`) ist die letzte App auf captain-kube und hat viele
produktive Nutzer. Sie zieht 1:1 nach karibik: gleiche Images, gleiches Chart, gleiche Hostnamen, gleiche
Keycloak-Version. Danach bedient captain-kube nichts mehr und kann in Phase 4 leergeräumt werden.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**
- prod, dev, demo und Landingpage laufen auf karibik mit allen Daten unter allen bisherigen Hostnamen.
- Für prod ein angekündigtes Wartungsfenster von **ca. 15–20 Minuten**; Landingpage ohne Ausfall; dev/demo mit
  kurzem Fenster, das zugleich die Generalprobe für prod ist.
- Jeder Schritt hat ein Rollback, bis zum DNS-Wechsel ohne Datenverlust.
- prod hat auf karibik endlich ein **Backup** (heute gibt es keins, siehe 3.1).

**Nicht-Ziele**
- Kein Upgrade von Chart (0.4.0), Images oder Keycloak (prod bleibt 26.2.1, dev 26.8.3).
- Keine Änderung am hopps.cloud-Repo **vor** dem Cutover (beide Cluster lesen dieselben Pfade; jede Änderung dort
  löst auch auf captain-kube ein Helm-Upgrade aus).
- Kein Umzug der Objektdaten: Dokumente liegen in DigitalOcean Spaces (`fra1`) und bleiben dort.
- Kein Umbau auf die zentrale `cnpg-cluster`-Datenbank; jede Umgebung behält ihren eigenen CNPG-Cluster.

**Anti-Ziele**
- **Split-Brain:** prod läuft nie gleichzeitig auf beiden Clustern schreibend. Ein Deploy-Commit im hopps-Repo darf
  captain-kube nach dem Cutover nicht wieder hochfahren.
- Die alte Datenbank auf captain-kube geht verloren, bevor karibik sich bewährt hat (Rückfallebene).
- Test-Instanzen auf karibik schreiben in produktive Fremdsysteme (DO-Spaces-Bucket, Keycloak-Admin-API, Resend).

## 3. Ist-Stand (erhoben 2026-12-17)

### 3.1 Wichtigste Befunde

1. **prod hat kein Backup.** CNPG-Cluster ohne `spec.backup`, keine ScheduledBackups, Longhorn auf captain-kube
   ohne Backup-Ziel, 1 Instanz, Volume mit 1 Replica. Die einzige Kopie der Kundendaten liegt auf einer Platte.
2. **Kleine Datenmengen:** prod `org` 21 MB, `keycloak` 14 MB, alles unter 60 MB. Dump/Restore dauert Sekunden.
   Die Ausfallzeit wird von App-Start und DNS bestimmt, nicht von den Daten.
3. **Keine App-PVCs.** org, zugferd, az-document-ai nutzen `emptyDir`; Dokumente liegen in DO Spaces.
4. **org spricht Keycloak über die öffentliche URL** `https://id.hopps.cloud` (Hairpin). API und Keycloak müssen
   gemeinsam umziehen, `api.` und `id.` im selben DNS-Schritt.
5. **demo hängt an dev:** demo hat kein eigenes Keycloak, die Clients `hopps-demo-*` liegen im Realm von
   `id.dev.hopps.cloud`. dev und demo ziehen gemeinsam um.
6. **ServiceAccount `hopps-dev/hopps-external-user`** (Vollzugriff auf alle vier hopps-Namespaces) wird aktiv genutzt
   (Token zuletzt 2026-12-16), vermutlich lokale kubeconfigs der hopps-Entwickler.
7. **Eigener SOPS-Key:** Das hopps-Repo verschlüsselt mit `age13pk722…0ssqunv0gtls46qwsafrt0s` (Secret
   `sops-hopps-age`). Den gibt es auf karibik noch nicht.
8. **DNS liegt laut NS-Records bei Hetzner** (`ns1.your-server.de`, `ns3.second-ns.de`, `ns.second-ns.com`), nicht bei
   all-inkl; nur die Mail von hopps.app (MX `w01d5c3f.kasserver.com`) liegt bei all-inkl. TTL überall 7200 s.
   Manuel stellt die hopps-Records bei Hetzner um (bestätigt 2026-12-17).

### 3.2 Inventar

| Umgebung | Namespace | Workloads (Image-Tag) | RAM (Leerlauf) | Daten |
| --- | --- | --- | --- | --- |
| prod | `hopps-prod` | admin 378, frontend 1698, org 1217, zugferd 1217, az-document-ai 1217, Keycloak `275-keycloak-26.2.1`, CNPG PG 17.4 | ca. 3 GiB (org 833Mi, KC 949Mi) | `org` 21 MB (34 Tab.), `keycloak` 14 MB (Realm `hopps`: 134 User, GitHub-IdP, SMTP Resend); `fin`/`openfga`/`app` leer |
| dev | `hopps-dev` | admin 385, frontend 1707, org 1224, zugferd 1217, az-document-ai 1224, Keycloak `296-keycloak-26.8.3`, Greenmail, Roundcube, PG 17.4 | ca. 3 GiB | `org` 12 MB, `keycloak` 14 MB (115 User, enthält die demo-Clients), `hopps-app` 8,9 MB |
| demo | `hopps-demo` | wie prod ohne Keycloak, plus Greenmail/Roundcube, PG 17.4 | ca. 2 GiB | `org` 11 MB |
| Landingpage | `hopps-landingpage` | `landing-page:v41` | 76 Mi | keine (Kontaktformular über Resend-API) |

Alle Workloads ohne Requests/Limits, 1 Replica, keine NetworkPolicies. Chart `hopps` 0.4.0 aus
`oci://ghcr.io/hopps-app/hopps`, Flux liest `ssh://git@github.com/hopps-app/hopps.cloud` (öffentliches Repo).
Overlays nutzen aus `cluster-secrets` nur `DOMAIN_2` (`hopps.cloud`, auf karibik gleich gesetzt).

**Hostnamen und Zertifikate** (alle HTTP-01, letsencrypt-prod):

| Umgebung | Hosts | Zertifikat gültig bis |
| --- | --- | --- |
| prod | `hopps.cloud`, `api.`, `admin.`, `id.` | admin 2027-01-17, api/id 2027-01-21, frontend 2027-03-08 |
| dev | `dev.`, `api.dev.`, `admin.dev.`, `id.dev.`, `mail.dev.` | 2027-01-17 bis 2027-02-19 |
| demo | `demo.`, `api.demo.`, `admin.demo.` | 2027-01-21 bis 2027-03-09 |
| Landingpage | `hopps.app` | 2027-01-26 |

**DNS heute:** alle oben genannten Hosts plus `www.hopps.cloud`, `www.hopps.app`, `dtrack.hopps.cloud`,
`dtrack.hopps.app` und die Wildcards `*.hopps.cloud`, `*.hopps.app` als A-Record auf `46.4.68.185` (captain-kube).
`time.` und `vault.hopps.cloud` zeigen schon auf karibik `2.31.111.21`. Keine CNAMEs, kein AAAA.

**Egress:** `smtp.resend.com:587` (prod org, Keycloak-SMTP), Resend-API (Landingpage),
`fra1.digitaloceanspaces.com`, Azure Document AI und Azure OpenAI, GitHub (Keycloak-IdP), ghcr.io, docker.io.

**Verwaist, zieht nicht mit:** PVC `data-hopps-kafka-controller-0` in allen drei Umgebungen, in demo StatefulSet/PVC
`hopps-fin-postgresql` und Service `hopps-fin` (Chart 0.1.4), abgelaufene Secrets `kafka-tls`/`swagger-tls`.

### 3.3 Ziel karibik

CNPG-Operator 1.25.1 und PG 17.4 wie auf captain-kube; StorageClass `longhorn-postgres-replica-storage` vorhanden;
Traefik v3.7.7 und cert-manager v1.21.0 wie auf captain-kube; Kubernetes 1.36 (captain-kube 1.31).
Platz: Longhorn auf barbossa 684 G frei; hopps braucht 6 × 10 Gi. RAM: barbossa (64 GiB) hat Luft, gibbs
(7,5 GiB) ist schon zu 79 % belegt. hopps braucht für alle drei Umgebungen ca. 9–10 GiB.

## 4. Entscheidungen (Vorschläge, zur Abstimmung)

| Thema | Vorschlag | Begründung / verworfen |
| --- | --- | --- |
| Reihenfolge | **0** Sofort-Backup prod → **1** Vorbereitung karibik → **2** Landingpage + dtrack-Hosts → **3** dev + demo (Generalprobe) → **4** prod → **5** Nacharbeiten | Vom harmlosesten zum kritischsten. dev/demo nutzen dasselbe Chart und dieselben Schritte wie prod; was dort hakt, hakt nicht im prod-Fenster. |
| Flux-Anbindung | Auf karibik eigene Kustomizations `hopps-*` in `clusters/karibik/` (wie captain-kube), GitRepository `hopps` per **HTTPS ohne Secret** (Repo ist öffentlich). Pfade im hopps-Repo bleiben gleich. | Keine Änderung am hopps-Repo nötig. Der Deploy-Workflow dort committet nur Image-Tags und funktioniert unverändert. |
| Karibik-spezifisches | Über `spec.patches` der Flux-Kustomizations in **diesem** Repo: Memory-Requests für org/Keycloak/zugferd/az-document-ai (damit hopps auf barbossa landet, nicht auf dem vollen gibbs), Suspend der HelmRelease in der Vorbereitungsphase. | captain-kube bleibt unberührt. Requests später ins hopps-Repo übernehmen, wenn captain-kube weg ist. |
| SOPS | Secret `sops-hopps-age` **per GitOps**: derselbe Key, mit dem karibik-Recipient verschlüsselt in `infrastructure/karibik/configs/sops-hopps-age-encrypted.env` (Manuel 2026-12-17: nichts manuell rüberkopieren, hopps-Repo bleibt unverändert). | Keine Neuverschlüsselung im hopps-Repo, kein Out-of-band-Secret. |
| Zertifikate | **Entschieden 2026-12-17: nicht kopieren** (Manuel: nichts manuell rüberkopieren). cert-manager stellt nach dem DNS-Wechsel per HTTP-01 neu aus; bei Backoff die `Certificate` im Namespace löschen. Ca. 1 Minute Zertifikatsfehler je Host. Ursprünglicher Vorschlag: TLS-Secrets **mit Annotations** von captain-kube kopieren, bevor die Ingresses auf karibik entstehen (wie bei Kimai). Bei prod im Fenster erneut kopieren (neuester Stand). | Hosts sind sofort nach dem DNS-Wechsel gültig, kein Warten auf HTTP-01, kein Anlaufen gegen Let's-Encrypt-Limits. Hinweis: admin-Zertifikate (bis 2027-01-17) erreichen ab ca. 2026-12-18 die Erneuerungsschwelle; auf karibik scheitert die Erneuerung bis zum DNS-Wechsel (Backoff, unkritisch, das alte Zertifikat bleibt gültig). |
| Testen vor DNS | Mit `/etc/hosts`-Einträgen bzw. `curl --resolve <host>:443:2.31.111.21` auf Manuels Mac. | Echte Hostnamen, echte Zertifikate, kein DNS nötig. |
| Datentransfer | `pg_dump -Fc` je DB aus dem CNPG-Primary auf captain-kube → Mac → `pg_restore --no-owner --role=<owner>` in die von den `Database`-CRs angelegten DBs auf karibik (vorher `DROP SCHEMA public CASCADE; CREATE SCHEMA public AUTHORIZATION <owner>`). Umgezogen werden `org` und `keycloak` (dev zusätzlich `hopps-app`); `fin`/`openfga`/`app` sind leer. | 60 MB, gleiche PG-Version. Verworfen: logische Replikation (CNPG Publication/Subscription, `wal_level=logical` ist an), weil sie eine Netzverbindung karibik → captain-kube-Postgres bräuchte und bei dieser Datenmenge nichts spart. |
| prod vorab | Kustomization `hopps-prod` auf karibik vorab ausrollen mit **HelmRelease suspended**: Namespace, Secrets, Middlewares, CNPG-Cluster und DBs entstehen, aber keine App-Pods. | Im Fenster bleiben nur Restore + Helm-Install. Kein Test-Lauf von prod-org auf karibik vorab, weil der denselben DO-Spaces-Bucket und über `id.hopps.cloud` das produktive Keycloak nutzen würde. Die Generalprobe dafür ist dev/demo. |
| Keycloak-Hairpin | org erreicht `id.hopps.cloud` über das öffentliche DNS. TTL vorher auf 300 s; Restrisiko max. 5 Minuten, in denen org auf karibik noch die alte IP sieht. **Prüfen:** ob das Chart `hostAliases` für org erlaubt; dann per Kustomization-Patch `id.hopps.cloud` → `2.31.111.21` fest eintragen und das Risiko ist weg. | — |
| Nachzügler mit altem DNS | **Optional, empfohlen für prod:** Nach dem Stopp auf captain-kube dort eine Traefik-`IngressRouteTCP` mit `HostSNI(...)` und TLS-Passthrough auf einen `ExternalName`-Service `2.31.111.21:443` anlegen. Clients mit altem DNS-Cache (Mobile-App!) landen dann trotzdem auf karibik. | Ohne das sehen Nachzügler bis zu 2 h (alte TTL) bzw. 5 min (neue TTL) einen Fehler. Kostet wenig und ist rein additiv. |
| Alte Instanz | Kustomizations `hopps-*` auf captain-kube im Fenster suspenden, danach per Commit `suspend: true` in Git (**nicht** löschen, `prune: true` würde Namespace und Datenbank löschen). HelmReleases suspended, Deployments/StatefulSet auf 0, CNPG-Cluster bleibt laufen. | Verhindert, dass ein Deploy-Commit im hopps-Repo prod auf captain-kube wieder startet (Split-Brain). Alte DB bleibt Rückfallebene bis Phase 4. |
| Network Policies | Erst **ohne** CiliumNetworkPolicies umziehen (wie heute), danach in einem eigenen Schritt default-deny + Freigaben (Traefik, CNPG, Egress-FQDNs aus 3.2) im karibik-Overlay dieses Repos, mit Hubble-Beobachtung. | Keine Verhaltensänderung im Umzug. Policies sind Karibik-Konvention, aber ein Fehler dort im prod-Fenster wäre teuer. |
| Backup auf karibik | **dev/demo: ab Ausrollen** per Patch der Flux-Kustomization (Barman nach `s3://hopps/karibik-hopps-<env>/`, ScheduledBackup alle 12 h in `infrastructure/karibik/hopps/<env>`). prod genauso mit seinem Umzug. Ursprünglich: direkt nach dem prod-Cutover im hopps-Repo: `barmanObjectStore` nach DO Spaces `s3://hopps/karibik-hopps-prod/` + tägliches `ScheduledBackup`, Retention 30 Tage (wie `cnpg-cluster`). dev/demo optional. | Heute gar kein Backup. Vorher nicht, weil es captain-kube mitändern würde. |
| hopps-Entwicklerzugang | ServiceAccount `hopps-external-user` + Rollen auf karibik in `clusters/karibik/hopps-*.yaml` anlegen, neuer Token, neue kubeconfig an das hopps-Team. **Offen:** Port 6443 ist auf karibik nur für Admins über den LB `fontaene-der-jugend` offen; Quell-IPs der Entwickler freigeben oder anderer Weg. | — |
| Backups lokal | Unter `~/Backups/hopps-cutover-<datum>/` je Schritt (siehe 6). | Wie bei den anderen Umzügen. |

## 5. Ablauf

### Schritt 0 – Sofort-Backup prod (unabhängig vom Umzug, rein lesend)

`pg_dump -Fc` und `pg_dump` (SQL) von `org` und `keycloak` aus `hopps-prod/postgres-cluster-1` nach
`~/Backups/hopps-prod-<datum>/`, dazu `pg_dumpall --globals-only`. Keine Auswirkung auf den Betrieb.
Empfehlung: heute, weil es bis zum Cutover die einzige Kopie außerhalb der einen Platte ist.

### Schritt 1 – Vorbereitung karibik (PR 1, kein Nutzer merkt etwas)

1. `sops-hopps-age` nach karibik kopieren (out-of-band, `kubectl get … -o yaml` ohne `metadata.uid/resourceVersion`).
2. **PR 1** in diesem Repo:
   - `clusters/karibik/hopps-gitrepository.yaml` (HTTPS, Branch `main`).
   - `clusters/karibik/hopps-landingpage.yaml`, `hopps-dev.yaml`, `hopps-demo.yaml`, `hopps-prod.yaml`: wie captain-kube
     (dependsOn `longhorn`, `cloudnative-pg-operator`, zusätzlich `traefik`, `cluster-issuer`), SOPS mit
     `sops-hopps-age`, `substituteFrom cluster-secrets`, ServiceAccount/Rollen, Memory-Requests als `patches`.
     **Alle vier mit `suspend: true`**, damit vor dem Kopieren der Zertifikate keine Ingresses entstehen.
3. TLS-Secrets für Landingpage, dev und demo von captain-kube in die (dann vorhandenen) Namespaces kopieren. Da die
   Namespaces erst mit der Kustomization entstehen: Namespaces vorher per `kubectl create ns` anlegen (Flux übernimmt
   sie) oder Secrets direkt nach dem ersten Apply kopieren, bevor cert-manager einen Order startet. Vorschlag: ersteres.
4. Prüfen: `helm template` des Charts 0.4.0 mit den Overlay-Werten gegen Kubernetes 1.36 (kubeconform), um entfernte
   APIs auszuschließen. Mit Manuel klären, ob Azure oder DO Spaces eine IP-Allowlist auf `46.4.68.185` haben (die
   Egress-IPs von karibik sind die Node-IPs).
5. DNS (Manuel): **TTL aller hopps-Records auf 300 s senken**, mindestens 2 h (besser einen Tag) vor Schritt 2.

### Schritt 2 – Landingpage und dtrack-Hosts (ohne Ausfall)

1. `hopps-landingpage` auf karibik resumen. Testen: `curl --resolve hopps.app:443:2.31.111.21 https://hopps.app`,
   Kontaktformular einmal absenden.
2. DNS (Manuel): `hopps.app` und `www.hopps.app` → `2.31.111.21`. Beide Cluster liefern dieselbe Seite, also kein Ausfall.
3. dtrack: DNS `dtrack.hopps.cloud`, `dtrack.hopps.app` → `2.31.111.21`, dann im karibik-dtrack-Overlay den
   Delete-Patch für `dtrack-dependency-track-cloud` entfernen (HTTP-01, ca. 1 Minute Zertifikatfehler; heute liefert
   captain-kube dort ohnehin 503).
4. Nach einem Tag: Landingpage auf captain-kube suspenden und auf 0.

### Schritt 3 – dev und demo (Generalprobe, Fenster ca. 20 Minuten)

> **Stand 2026-12-21: umgezogen.** captain-kube um 11:33:58 UTC gestoppt, auf karibik ab 11:38 UTC (Ausfall bis zum
> DNS-Wechsel ca. 4 Minuten plus DNS). Exakte Zählungen aller Tabellen vorher/nachher identisch (dev: 75 Organisationen,
> 116 Keycloak-User; demo: 43 Organisationen). Sicherungen unter `~/Backups/hopps-cutover-2026-12-21/`. Abweichungen:
> `/tmp` im CNPG-Pod read-only und stdin-Streams zur karibik-API brachen ab, daher Dumps per `kubectl cp` nach
> `/controller`, SHA256 geprüft, `pg_restore --single-transaction --exit-on-error`, danach gelöscht; der dev-org-Dump
> enthält ein eigenes `SCHEMA public`, deshalb Schema vorher gelöscht und mit Owner `org` neu angelegt. Im Fenster auf
> karibik `flux suspend ks` + `flux resume hr` statt Commit; danach Commit: Suspend-Patch raus, healthChecks an,
> captain-kube `suspend: true`. org loggte bis zum DNS-Wechsel „OIDC Server is not available“ (id.dev zeigte noch auf
> das gestoppte Keycloak auf captain-kube) und fing sich danach ohne Neustart. DNS-Wechsel am Nachmittag, alle acht
> Zertifikate per HTTP-01 ohne Eingriff ausgestellt (admin-Hosts nach kurzem Self-Check-Backoff).

Vorher Nutzer von demo informieren (Interessenten/Vorführungen). Ablauf exakt wie prod in Schritt 4, mit
`hopps-dev` + `hopps-demo` gemeinsam:

1. Backups (siehe 6).
2. captain-kube: Kustomizations `hopps-dev`, `hopps-demo` und HelmReleases suspenden, alle Deployments und das
   Keycloak-StatefulSet auf 0. CNPG bleibt laufen.
3. Finaler Dump von dev (`org`, `keycloak`, `hopps-app`) und demo (`org`).
4. karibik: Kustomizations resumen mit HelmRelease suspended (Patch), CNPG-Cluster abwarten, Restore, Zählwerte
   vergleichen (`user_entity`, größte org-Tabellen).
5. HelmReleases resumen (Patch entfernen bzw. `flux resume hr`), Pods abwarten, mit `/etc/hosts` testen: Login dev und
   demo, ein Dokument öffnen (DO Spaces), Mail in Roundcube.
6. DNS (Manuel): `dev.`, `api.dev.`, `admin.dev.`, `id.dev.`, `mail.dev.`, `demo.`, `api.demo.`, `admin.demo.` → karibik.
7. Ohne `/etc/hosts` erneut testen. Zeiten notieren: sie sind die Schätzung für prod.

### Schritt 4 – prod (angekündigtes Wartungsfenster, ca. 15–20 Minuten Ausfall)

> **Stand 2026-12-21: umgezogen**, auf Manuels Wunsch vorgezogen auf 18:37 Uhr (in den 30 min davor war nur Manuel
> online, 2 h ohne Änderung). captain-kube um 17:37:07 UTC gestoppt, Restore 17:38:16, Pods Ready 17:39:10, DNS-Wechsel
> durch Manuel um ca. 17:41 UTC; Ausfall ca. 5 Minuten plus DNS. Exakte Zählungen aller Tabellen identisch (142
> Keycloak-User, 89 Organisationen, 454 Dokumente, 1.394 Transaktionen). Erstes Barman-Backup nach
> `s3://hopps/karibik-hopps-prod/` vor dem Fenster. Sicherungen unter `~/Backups/hopps-cutover-2026-12-21/prod/`.
> `openfga`/`fin` vorher aus dem hopps-Repo entfernt (hopps-app/hopps.cloud#7). Landingpage zusammen mit prod
> umgestellt (`hopps.app`, `www.hopps.app`). Keine IngressRouteTCP-Weiterleitung (TTL 300 s).

**Vorher:** PR 1 und Schritt 3 erfolgreich; `hopps-prod` auf karibik läuft im Vorbereitungsmodus (CNPG-Cluster und
leere DBs da, HelmRelease suspended); TTL ist 300 s; Nutzer per Mail/In-App informiert; Zeitpunkt mit wenig Last
(Abend oder Wochenende); im hopps-Team ist für das Fenster **kein Deploy-Commit** geplant.

| # | Schritt | Dauer |
| --- | --- | --- |
| 1 | Backups (siehe 6), Zählwerte notieren | vor dem Fenster |
| 2 | **Fenster beginnt.** captain-kube: `flux suspend ks hopps-prod`, `flux suspend hr hopps -n hopps-prod`, Deployments admin/frontend/org/zugferd/az-document-ai und StatefulSet Keycloak auf 0. Ab jetzt keine Schreibzugriffe. | 1 min |
| 3 | Optional: `IngressRouteTCP`-Weiterleitung auf captain-kube anlegen (siehe Entscheidungen) | 1 min |
| 4 | Finaler Dump `org` und `keycloak` aus `postgres-cluster-1` → `~/Backups/hopps-cutover-<datum>/prod/` | < 1 min |
| 5 | karibik: Schema leeren, `pg_restore`, Zählwerte vergleichen (134 User in `hopps`; `trade_party`, `banktransaction`, `audit_log`, `document`) | 2 min |
| 6 | TLS-Secrets `api-tls`, `frontend-tls`, `admin-tls`, `keycloak-tls` frisch von captain-kube kopieren | 1 min |
| 7 | HelmRelease auf karibik freigeben; Keycloak und org starten (Quarkus, ca. 1–3 min) | 3–5 min |
| 8 | Test über `/etc/hosts`: Login mit GitHub und mit Passwort, Organisation öffnen, Dokument anzeigen, admin-Konsole | 3 min |
| 9 | **Go/No-Go.** Bei Go: DNS (Manuel) `hopps.cloud`, `api.`, `admin.`, `id.` → `2.31.111.21` | 2 min |
| 10 | Nach Ablauf der TTL ohne `/etc/hosts` testen, Logs von org und Keycloak beobachten. **Fenster endet.** | 5 min |

**Nach dem Fenster (PR 2):** `suspend: true` für `hopps-*` auf captain-kube in Git; HelmRelease-Suspend-Patch für
prod auf karibik entfernen; Doku. Eine Stunde später und am nächsten Tag: Logs, Fehlerraten, Login-Fehler prüfen.

### Schritt 5 – Nacharbeiten

1. DNS (Manuel): Wildcards `*.hopps.cloud`, `*.hopps.app` und `www.hopps.cloud` auf `2.31.111.21`; TTL zurück auf 7200.
2. Backup für prod auf karibik im hopps-Repo (siehe Entscheidungen), ersten Backup-Lauf und einen Test-Restore prüfen.
3. Memory-Requests ins hopps-Repo übernehmen, Patches hier entfernen.
4. CiliumNetworkPolicies als eigener Schritt.
5. Neue kubeconfig für das hopps-Team, alten Token auf captain-kube widerrufen.
6. karibik-Monitoring: prüfen, dass CNPG-PodMonitor und Keycloak-ServiceMonitor der hopps-Namespaces erfasst werden
   und ein Ausfall von `api.hopps.cloud` alarmiert.
7. Phase-3-Tabelle und Abschnitt in `docs/clusters/gitops-karibik.md`, CLAUDE.md.
8. Aufräumen der Rückfallebene (CNPG-Cluster, PVCs, verwaiste Kafka/fin-Reste) erst in Phase 4.

## 6. Backups (lokal auf Manuels Mac)

`~/Backups/hopps-cutover-<datum>/<umgebung>/`, je Umgebung vor ihrem Fenster:
- `pg_dump -Fc` **und** SQL-Dump jeder nicht leeren DB, `pg_dumpall --globals-only`
- Zählwerte als Textdatei (`counts-before.txt`, nach dem Restore `counts-after.txt`)
- YAML der TLS-Secrets und der laufenden HelmRelease (`helm get values -a`) zur Wiederherstellung
- Für prod zusätzlich Keycloak-Realm-Export (`kc.sh export --realm hopps` im Pod, ohne Neustart nicht möglich;
  alternativ reicht der DB-Dump, da gleiche Version)

## 7. Rollback

| Zeitpunkt | Rollback | Datenverlust |
| --- | --- | --- |
| Vor DNS-Wechsel (Schritt 4.1–4.8) | captain-kube: HelmRelease/Kustomization resumen, Deployments und Keycloak auf 1; ggf. IngressRouteTCP löschen. karibik: HelmRelease suspenden. | keiner, captain-kube wurde nur gestoppt |
| Nach DNS-Wechsel, Problem in den ersten Stunden | karibik stoppen, Dump von karibik ziehen, in captain-kube einspielen (Schema leeren + Restore), captain-kube starten, DNS zurück | keiner, wenn der Rück-Dump gezogen wird |
| Nach Tagen | wie oben; Rückfallebene bleibt bis Phase 4 | — |

Landingpage: DNS zurück, captain-kube läuft parallel weiter. dtrack-Hosts: DNS zurück (captain-dtrack ist aus, also nur
Fehlerseite).

## 8. Offene Fragen an Manuel

1. ~~DNS-Anbieter~~ – geklärt 2026-12-17: Manuel stellt `hopps.cloud` und `hopps.app` bei **Hetzner** um.
2. **Sofort-Backup prod (Schritt 0)** heute ausführen? Rein lesend, ohne Auswirkung.
3. Gibt es bei Azure, DO Spaces oder Resend eine IP-Allowlist für `46.4.68.185`?
4. Wer nutzt `hopps-external-user`, und wie sollen die Entwickler auf karibik zugreifen (Port 6443 ist dort nur für
   Admins offen)?
5. Wunschtermine für das dev/demo- und das prod-Fenster, und wer informiert die Nutzer?
6. IngressRouteTCP-Weiterleitung für Nachzügler (empfohlen) ja/nein?
