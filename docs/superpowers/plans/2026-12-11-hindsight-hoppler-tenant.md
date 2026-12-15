# Hindsight: eigener Zugang und eigenes Schema für Hoppler – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Hoppler bekommt in der bestehenden Hindsight-Instanz auf karibik einen eigenen API-Key mit eigenem Postgres-Schema, eine eigene UI und Zugriff auf die Daten-API aus dem Internet; der Hermes-Key bleibt von außen unbrauchbar.

**Architecture:** Der API-Pod lädt die `StaticKeysTenantExtension` (zwei Python-Dateien als ConfigMap, kein eigenes Image) und bildet jeden Key auf ein Schema `user_<name>` ab. Ein eigener Host führt unter `/` zu einer zweiten Control Plane mit Hopplers Key und unter `/v1` und `/mcp` über eine Traefik-`IngressRoute` zur Daten-API, die nur Anfragen mit Hopplers `Authorization`-Header durchlässt. Das bestehende Gedächtnis zieht per `export-bank`/`import-bank` von `public` nach `user_manuel` um.

**Tech Stack:** Flux (Kustomization, HelmRelease, postBuild-Substitution), Kustomize, Helm-Chart `hindsight` 1.2.1, SOPS/age, Traefik v3.7 (IngressRoute-CRD), Cilium-NetworkPolicies, CloudNative-PG.

**Spec:** `docs/superpowers/specs/2026-12-11-hindsight-hoppler-tenant-design.md`

## Global Constraints

- Benutzer `manuel` → Schema `user_manuel`, Benutzer `hoppler` → Schema `user_hoppler` (Präfix `user` ist der Default, nicht setzen).
- Der bestehende Key in `infrastructure/karibik/hindsight/hindsight-api-key-encrypted.env` bleibt unverändert und ist der Key von `manuel`. Hopplers Key darf nie in diese Datei (das Hermes-Overlay bindet sie ein).
- Hopplers Key: `openssl rand -hex 32` (nur Hex, weil er in einer Traefik-Regel und in einer kommagetrennten Liste steht).
- Host: `hindsight-hoppler.hummler.com`, im Repo nur als `${HINDSIGHT_HOPPLER_DOMAIN}`.
- Extension-Quelle: `vectorize-io/hindsight`, Tag `v1.2.1` (Commit `b5e6d3d2b2a841d0615e853c8a9f691cfb623874`), Pfad `hindsight-extensions/static-keys-tenant/hindsight_ext_static_keys_tenant/`. Dateien unverändert übernehmen.
- Keine Secret-Werte in Ausgaben, Commit-Messages oder der Doku. `kubectl` immer mit `--context karibik`.
- Alle Repo-Änderungen gehen in **einen** Commit; `main` ist der Deploy-Branch. Commit und Push nur nach Freigabe durch Manuel, der Push ist Teil von Task 5.
- YAML-Kommentare auf Deutsch ohne Umlaute (wie im Bestand), Markdown mit Umlauten.

## Review Focus

1. **Tenant-Schema lässt sich als Rolle `hindsight` nicht anlegen** (`vector` liegt in `public`, als Superuser angelegt): Erwartet wird, dass das vor dem Import auffällt und der Revert den alten Zustand herstellt. → Task 5, Schritt 5.
2. **Hermes schreibt zwischen Rollout und Import in eine neue leere Bank** (dann scheitert `import-bank`, weil die Zielbank existiert): Hermes ist währenddessen gestoppt. → Task 5, Schritt 1 und 6.
3. **Anfrage von außen mit dem gültigen Hermes-Key**: darf die API nicht erreichen. → Task 5, Schritt 8.
4. **Flux-Substitution**: ein `$` im Extension-Quelltext oder eine fehlende Variable `HINDSIGHT_HOPPLER_*` lässt die Kustomization scheitern. → Task 1, Schritt 3 und Task 4, Schritt 4.
5. **Bestehende Control Plane verteilt auf Hopplers Pod** (gleiche Selector-Labels würden die Tenants mischen): → Task 3, Schritt 3.

---

## Dateien

| Datei | Aufgabe |
| --- | --- |
| `infrastructure/base/apps/hindsight/extensions/hindsight_ext_static_keys_tenant/{__init__,extension}.py` | neu: Extension, unverändert von Upstream |
| `infrastructure/base/apps/hindsight/kustomization.yaml` | ConfigMap `hindsight-extensions` |
| `infrastructure/base/apps/hindsight/helm-release.yaml` | Tenant-Modus, Volume, `PYTHONPATH` |
| `infrastructure/karibik/hindsight/hindsight-tenants-encrypted.yaml` | neu: Secret-Manifest mit Values-Block für `HINDSIGHT_API_TENANT_USERS` |
| `infrastructure/karibik/hindsight/hindsight-hoppler-encrypted.env` | neu: Keys für Hopplers Control Plane |
| `infrastructure/karibik/hindsight/patch-hoppler-control-plane.yaml` | neu: zweite Control Plane über `extraObjects` |
| `infrastructure/karibik/hindsight/hoppler.yaml` | neu: Ingress, IngressRoute, Cilium-Regel |
| `infrastructure/karibik/hindsight/kustomization.yaml` | Secrets, Ressourcen, Patch einbinden |
| `infrastructure/karibik/configs/secret-encrypted.env`, `secret.env.example` | zwei neue Variablen |
| `docs/clusters/gitops-karibik.md` (4g), `CLAUDE.md` | Doku |

---

### Task 1: Extension als ConfigMap in den API-Pod

**Files:**
- Create: `infrastructure/base/apps/hindsight/extensions/hindsight_ext_static_keys_tenant/__init__.py`, `extension.py`
- Modify: `infrastructure/base/apps/hindsight/kustomization.yaml`, `infrastructure/base/apps/hindsight/helm-release.yaml`

**Interfaces:**
- Produces: ConfigMap `hindsight-extensions` (Keys `__init__.py`, `extension.py`); das HelmRelease erwartet ein Secret `hindsight-tenants` mit Key `values.yaml` (Values-Block `api.secrets.HINDSIGHT_API_TENANT_USERS`, liefert Task 2).

- [ ] **Step 1: Dateien holen**

```bash
D=infrastructure/base/apps/hindsight/extensions/hindsight_ext_static_keys_tenant; mkdir -p $D
for f in __init__.py extension.py; do gh api "repos/vectorize-io/hindsight/contents/hindsight-extensions/static-keys-tenant/hindsight_ext_static_keys_tenant/$f?ref=v1.2.1" -H "Accept: application/vnd.github.raw" > $D/$f; done
wc -c $D/*
```

Expected: 324 und 17054 Bytes.

- [ ] **Step 2: ConfigMap in `kustomization.yaml` (Base)**

`configMapGenerator` mit `name: hindsight-extensions`, beiden Dateien, `options.disableNameSuffixHash: true` und `options.annotations` `kustomize.toolkit.fluxcd.io/substitute: disabled`. Kommentar: Herkunft (Repo, Tag, Commit) und dass die Dateien bei einem Chart-Update gegen den neuen Tag zu vergleichen sind.

- [ ] **Step 3: Build prüfen**

Run: `kubectl kustomize infrastructure/base/apps/hindsight | grep -A6 "name: hindsight-extensions"`
Expected: ConfigMap mit der Annotation `substitute: disabled` und ohne Hash-Suffix.

- [ ] **Step 4: `helm-release.yaml` umstellen**

- `valuesFrom`: den Eintrag mit `targetPath: api.secrets.HINDSIGHT_API_TENANT_API_KEY` ersetzen durch Secret `hindsight-tenants`, `valuesKey: values.yaml`, **ohne** `targetPath` (Flux trennt bei `targetPath` am Komma der Liste, Helm-`--set`-Syntax). Der Eintrag für `controlPlane.secrets.HINDSIGHT_CP_DATAPLANE_API_KEY` bleibt.
- `api.env`: `HINDSIGHT_API_TENANT_EXTENSION: hindsight_ext_static_keys_tenant:StaticKeysTenantExtension`, neu `PYTHONPATH: /app/extensions`.
- `api.extraVolumes`: Volume `extensions` aus ConfigMap `hindsight-extensions`; `api.extraVolumeMounts`: zusätzlich `mountPath: /app/extensions/hindsight_ext_static_keys_tenant`, `readOnly: true`.
- `podAnnotations`: `hindsight-extensions/version: "v1.2.1"` (löst bei einem Update der Dateien den Neustart aus).
- Kommentare an Kopf und `valuesFrom` an das neue Modell anpassen.

- [ ] **Step 5: Chart-Rendering prüfen**

Die `spec.values` des HelmRelease in eine Datei schreiben, `helm template hindsight oci://ghcr.io/vectorize-io/charts/hindsight --version 1.2.1 -f <datei> --set api.secrets.HINDSIGHT_API_TENANT_USERS=a:b`.
Expected: Im API-Deployment stehen `PYTHONPATH`, der Mount `/app/extensions/hindsight_ext_static_keys_tenant`, die Env `HINDSIGHT_API_TENANT_USERS` aus `hindsight-secret`; `HINDSIGHT_API_TENANT_API_KEY` kommt nicht mehr vor.

### Task 2: Schlüssel anlegen

**Files:**
- Create: `infrastructure/karibik/hindsight/hindsight-tenants-encrypted.yaml`, `infrastructure/karibik/hindsight/hindsight-hoppler-encrypted.env`
- Modify: `infrastructure/karibik/hindsight/kustomization.yaml`, `infrastructure/karibik/configs/secret-encrypted.env`, `infrastructure/karibik/configs/secret.env.example`

**Interfaces:**
- Produces: Secret `hindsight-tenants` (Key `values.yaml`, darin `api.secrets.HINDSIGHT_API_TENANT_USERS`), Secret `hindsight-hoppler` (Keys `HINDSIGHT_CP_DATAPLANE_API_KEY`, `HINDSIGHT_CP_ACCESS_KEY`), Variablen `HINDSIGHT_HOPPLER_DOMAIN` und `HINDSIGHT_HOPPLER_API_KEY` in `cluster-secrets`.

- [ ] **Step 1: Werte erzeugen und verschlüsseln, ohne sie auszugeben**

In einer Shell: Manuels Key aus `hindsight-api-key-encrypted.env` per `sops -d` in eine Variable lesen, Hopplers Key und den UI-Access-Key mit `openssl rand -hex 32` erzeugen. Beide Dateien über stdin verschlüsseln (`sops -e --filename-override <Ziel> /dev/stdin`, aufgerufen in `infrastructure/karibik`, dort liegt `.sops.yaml`), nie als Klartext ins Repo schreiben. Manuels Key ohne den Wagenrücklauf am Zeilenende übernehmen (`tr -d '\r'`). In `configs/secret-encrypted.env` die zwei Variablen mit `sops set` ergänzen.

Inhalt vor dem Verschlüsseln:
- `hindsight-tenants-encrypted.yaml`: Secret `hindsight-tenants`, `stringData."values.yaml"` mit `api.secrets.HINDSIGHT_API_TENANT_USERS: "manuel:<Manuels Key>,hoppler:<Hopplers Key>"`
- `hindsight-hoppler-encrypted.env`: `HINDSIGHT_CP_DATAPLANE_API_KEY=<Hopplers Key>` und `HINDSIGHT_CP_ACCESS_KEY=<neu>`

- [ ] **Step 2: Prüfen, ohne Werte zu zeigen**

Per `sops -d` und einem kleinen Skript: Die Liste hat genau zwei Einträge `manuel` und `hoppler`; Manuels Key darin ist identisch mit `HINDSIGHT_API_KEY`; Hopplers Key ist an allen drei Stellen identisch, 64 Hex-Zeichen und ungleich Manuels Key.
Expected: fünf Mal `ok`.

- [ ] **Step 3: `secretGenerator` im Overlay und Platzhalter in `secret.env.example`**

`hindsight-tenants-encrypted.yaml` unter `resources`, ein `secretGenerator`-Eintrag `hindsight-hoppler`; im Kommentar steht, warum Hopplers Key nicht in `hindsight-api-key-encrypted.env` gehört.

### Task 3: Zweite Control Plane für Hoppler

**Files:**
- Create: `infrastructure/karibik/hindsight/patch-hoppler-control-plane.yaml`
- Modify: `infrastructure/karibik/hindsight/kustomization.yaml`

**Interfaces:**
- Consumes: Secret `hindsight-hoppler` (Task 2).
- Produces: Service `hindsight-hoppler-control-plane`, Port 3000.

- [ ] **Step 1: Patch auf das HelmRelease `hindsight`**

`spec.values.extraObjects` mit einem Deployment und einem Service, beide `hindsight-hoppler-control-plane`:
- Labels und Selector: `app.kubernetes.io/name: hindsight-hoppler`, `app.kubernetes.io/component: control-plane`.
- Image als Helm-Template wie im Chart: `'{{ .Values.controlPlane.image.repository }}:{{ .Values.controlPlane.image.tag | default .Values.version | default .Chart.AppVersion }}'`.
- `serviceAccountName: '{{ include "hindsight.serviceAccountName" . }}'`, `automountServiceAccountToken: false`.
- Env `HINDSIGHT_CP_DATAPLANE_API_URL: '{{ include "hindsight.apiUrl" . }}'`, `NODE_ENV: production`, `HINDSIGHT_CP_HOSTNAME: 0.0.0.0`, `HINDSIGHT_CP_PORT: "3000"`; `envFrom` Secret `hindsight-hoppler`.
- Probes (TCP 3000), Ressourcen (100m/256Mi, Limit 1/1Gi) und beide Security-Contexts wie bei der bestehenden Control Plane im Base-HelmRelease.

- [ ] **Step 2: Patch im Overlay einbinden** (`patches:` mit `path`).

- [ ] **Step 3: Rendering prüfen**

Run: `kubectl kustomize infrastructure/karibik/hindsight`, daraus die `spec.values` des HelmRelease in eine Datei, dann `helm template` wie in Task 1.
Expected: zwei Control-Plane-Deployments. Der Selector des Service `hindsight-control-plane` (`app.kubernetes.io/name: hindsight`) trifft die Labels von Hopplers Pod **nicht**; das Image beider Deployments ist identisch.

### Task 4: Host, Traefik-Filter und Cilium-Regel

**Files:**
- Create: `infrastructure/karibik/hindsight/hoppler.yaml`
- Modify: `infrastructure/karibik/hindsight/kustomization.yaml`

**Interfaces:**
- Consumes: Service `hindsight-hoppler-control-plane:3000` (Task 3), Service `hindsight-api:8888`, Variablen aus Task 2.

- [ ] **Step 1: Ingress `hindsight-hoppler`**

`ingressClassName: traefik`, Annotation `cert-manager.io/cluster-issuer: letsencrypt-prod`, Host `${HINDSIGHT_HOPPLER_DOMAIN}`, Pfad `/` → `hindsight-hoppler-control-plane:3000`, TLS-Secret `hindsight-hoppler-tls`.

- [ ] **Step 2: IngressRoute `hindsight-hoppler-api`** (`traefik.io/v1alpha1`, EntryPoint `websecure`, `tls.secretName: hindsight-hoppler-tls`)

Zwei Routen:

```text
Host(`${HINDSIGHT_HOPPLER_DOMAIN}`) && (PathPrefix(`/v1`) || PathPrefix(`/mcp`)) && Header(`Authorization`, `Bearer ${HINDSIGHT_HOPPLER_API_KEY}`)
  → Service hindsight-api, Port 8888
Host(`${HINDSIGHT_HOPPLER_DOMAIN}`) && (PathPrefix(`/v1`) || PathPrefix(`/mcp`))
  → TraefikService noop@internal
```

Route 1 hängt an der Middleware `hindsight-hoppler-force-key` (`headers.customRequestHeaders.Authorization: "Bearer ${HINDSIGHT_HOPPLER_API_KEY}"`): Traefik prüft nur, ob einer der `Authorization`-Header passt, die API liest den ersten; die Middleware ersetzt alle durch Hopplers Key. Die zweite Route fängt alles ohne passenden Header ab, damit es nicht an die Control Plane fällt. Die erste gewinnt über die längere Regel; zur Sicherheit `priority` ausdrücklich setzen (erste höher).

- [ ] **Step 3: CiliumNetworkPolicy `allow-ingress-to-api-from-traefik`**

Endpoint `app.kubernetes.io/component: api`, Ingress von `io.cilium.k8s.policy.serviceaccount: traefik` im Namespace `traefik`, Port 8888. Kommentar: Der Filter auf Hopplers Key sitzt in der Traefik-Route, nicht hier.

- [ ] **Step 4: Build und Variablen prüfen**

Run: `kubectl kustomize infrastructure/karibik/hindsight | grep -o '\${[A-Z_]*}' | sort -u`
Expected: genau `${HINDSIGHT_DOMAIN}`, `${HINDSIGHT_HOPPLER_API_KEY}`, `${HINDSIGHT_HOPPLER_DOMAIN}`; alle drei stehen in `sops -d infrastructure/karibik/configs/secret-encrypted.env | cut -d= -f1`.

Run: `flux build kustomization hindsight --context karibik --path infrastructure/karibik/hindsight --kustomization-file <Auszug aus clusters/karibik/infrastructure.yaml> --dry-run`
Expected: Build ohne Fehler (im Dry-Run werden Variablen aus Secrets nicht ersetzt).

### Task 5: Doku, Commit, Rollout und Umzug

**Files:**
- Modify: `docs/clusters/gitops-karibik.md` (Abschnitt 4g), `CLAUDE.md`

Die Schritte 1 bis 9 greifen in den Cluster ein und halten Hermes für einige Minuten an. Vor Schritt 1 Manuels ausdrückliche Freigabe einholen.

- [ ] **Step 0: Doku 4g ergänzen**

Entscheidungstabelle (Zeile „Zugriff auf die Daten-API“ anpassen, neue Zeilen „Mehrere Benutzer“ und „Hoppler von außen“), Aufbau-Tabelle (neue Dateien), Betrieb (Benutzer hinzufügen, Key rotieren mit allen Stellen, Extension bei Chart-Update vergleichen), Stolpersteine (`418` von außen = falscher Key; Bank fehlt = falsches Schema). In `CLAUDE.md` den Hindsight-Eintrag um Hoppler ergänzen. `docs/clusters/gitops-karibik.md` hat fremde, nicht committete Änderungen: nur 4g anfassen.

- [ ] **Step 1: Hermes anhalten**

```bash
kubectl --context karibik -n hermes scale deploy/hermes --replicas=0
```

Nur skalieren. Die Flux-Kustomization `hermes` nicht aussetzen: `hindsight` hat `dependsOn: hermes` und wird erst angewendet, wenn `hermes` die neue Revision angewendet hat.

- [ ] **Step 2: Warten, bis nichts mehr in Arbeit ist**

Run: `kubectl --context karibik -n cnpg-cluster exec postgres-cluster-1 -c postgres -- psql -U postgres -d hindsight -Atc "select status, count(*) from public.async_operations group by 1"`
Expected: keine Zeile mit `pending` oder `processing`. Faktenzahl je `fact_type` für Bank `hermes` notieren.

- [ ] **Step 3: Export**

```bash
kubectl --context karibik -n hindsight exec deploy/hindsight-api -- sh -c 'mkdir -p /home/hindsight/.cache/migration && hindsight-admin export-bank --bank hermes --output /home/hindsight/.cache/migration/hermes-public.zip && ls -l /home/hindsight/.cache/migration'
```

- [ ] **Step 4: Commit und Push** (ein Commit, nur die Dateien dieses Plans; aus `gitops-karibik.md` nur, was Manuel freigibt), dann `flux --context karibik reconcile kustomization configs --with-source` und `hindsight`.

Expected: API-Pod `Running` und `ready`, im Log keine `ModuleNotFoundError` und kein `ValueError` der Extension. Der Pod legt beim Start die Schemas `user_manuel` und `user_hoppler` an. **Wird er nicht ready, hier abbrechen:** Commit reverten, pushen, Hermes wieder starten (Schritt 7); `public` ist unverändert.

- [ ] **Step 5: Schemas anlegen**

Run: `kubectl --context karibik -n hindsight exec deploy/hindsight-api -- hindsight-admin run-db-migration`, danach die Schemas der Datenbank auflisten.
Expected: `user_manuel` und `user_hoppler` existieren (der Befehl ist dann ein No-op).

- [ ] **Step 6: Import**

Vor dem Import prüfen: Es läuft kein Hermes-Pod, und die Zielbank `hermes` existiert in `user_manuel` noch nicht. Bricht der Import ab, die halbe Bank in der UI `hindsight.hummler.com` löschen und wiederholen (`import-bank` ist nicht atomar).

Run: `kubectl --context karibik -n hindsight exec deploy/hindsight-api -- hindsight-admin import-bank --archive /home/hindsight/.cache/migration/hermes-public.zip --schema user_manuel`
Expected: Faktenzahl je `fact_type` in `user_manuel.memory_units` für Bank `hermes` gleich der aus Schritt 2.

- [ ] **Step 7: Hermes starten**

```bash
kubectl --context karibik -n hermes scale deploy/hermes --replicas=1
```

Expected: `hermes memory status` zeigt Provider `hindsight`, kein `401` im Log.

- [ ] **Step 8: Von außen prüfen** (Keys per `sops -d` in Shell-Variablen, nie ausgeben)

| Anfrage an `https://hindsight-hoppler.hummler.com/v1/default/banks` | Erwartet |
| --- | --- |
| mit Hopplers Key | `200`, Liste ohne `hermes` |
| mit Manuels Key | `418` |
| ohne Header | `418` |
| zwei `Authorization`-Header: zuerst Manuels Key, dann Hopplers Key | `200`, Liste **ohne** `hermes` (die Middleware hat den Header ersetzt) |
| `/` im Browser | Login der Control Plane, nach Login keine Bank `hermes` |

Außerdem: `https://hindsight.hummler.com` zeigt die Bank `hermes` mit der Faktenzahl aus Schritt 2.

- [ ] **Step 9: Abschluss**

Hermes im Chat nach einer alten Erinnerung fragen. Hopplers Zugangsdaten (Host, wo der Key liegt) an Manuel melden, nicht den Key selbst. Die Daten in `public` und das Archiv auf dem Volume bleiben vorerst liegen; das Aufräumen ist ein eigener, späterer Schritt.
