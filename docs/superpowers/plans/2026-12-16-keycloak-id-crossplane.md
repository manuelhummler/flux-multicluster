# Keycloak `id.hummler.com` mit Crossplane – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Crossplane + provider-keycloak auf karibik, neue Keycloak-Instanz `id` unter `id.hummler.com`, Realm `hummler` und Manuels Admin-User als Crossplane-Ressourcen.

**Architecture:** Drei PRs nacheinander, jeder wird gemergt und im Cluster geprüft, bevor der nächste kommt. Crossplane-Core per HelmRelease (Base + karibik-Overlay), Provider als `pkg.crossplane.io/v1 Provider`. Instanz `id` nach dem Muster `keycloak-beg` (Operator-CR, eigene CNPG-DB, `bootstrapAdmin.service`). Inhalt als namespaced Managed Resources (`*.keycloak.m.crossplane.io`) im Namespace `keycloak-id-config`.

**Tech Stack:** FluxCD (Kustomization/HelmRelease), Crossplane v2.5.0 (Chart `crossplane`, charts.crossplane.io/stable), provider-keycloak v3.3.1 (`xpkg.crossplane.io/crossplane-contrib/provider-keycloak:v3.3.1`), Keycloak Operator 26.8.2, CloudNative-PG, Cilium, SOPS/age.

**Spec:** `docs/superpowers/specs/2026-12-16-keycloak-id-crossplane-design.md`

## Global Constraints

- Hostname `https://id.hummler.com` (strict), Realm-Name `hummler`, Issuer `https://id.hummler.com/realms/hummler`.
- Admin-User: Username `hummli`, Realm `master`, Realm-Rolle `admin`, Initialpasswort `temporary: true` aus SOPS.
- Realm und Admin-User: `deletionPolicy: Orphan`; `managementPolicies` ohne `Delete` (`["Observe","Create","Update","LateInitialize"]`).
- Kein Internet-Egress für Keycloak, kein IdP, kein SMTP. Altes Keycloak auf captain-kube und Instanzen `beg`/`pro-makler` nicht anfassen. Minecraft nicht anfassen.
- Jeder Namespace: Pod-Security `restricted`, `base/ciliumNetworkPolicy` (default-deny) + explizite Freigaben.
- Secrets nur SOPS-verschlüsselt (`infrastructure/karibik/.sops.yaml`), Dateien `*-encrypted.yaml|env`.
- Kommentare/Doku auf Deutsch wie im Repo, ohne Umlaute in YAML-Kommentaren (Repo-Konvention: ae/oe/ue).
- Keine Änderung am Cluster außer über gemergte PRs; PRs nur nach Manuels Merge wirksam.

## Review Focus

- Provider-Pod startet nicht unter PSS `restricted` → `DeploymentRuntimeConfig` muss securityContext setzen; Prüfung in Task 1 Step 6.
- Paket-Download aus `xpkg.crossplane.io` scheitert hinter default-deny (Redirects auf andere Hosts) → Hubble-Drops prüfen, FQDN-Liste erweitern (Task 1 Step 6).
- Crossplane-Webhooks (Core 9443, Provider 9443) vom API-Server blockiert → Konvertierung der CRDs scheitert, Ressourcen bleiben ohne Status (Task 1/3).
- Provider erreicht `id-service` nicht oder Token-Issuer-Mismatch bei interner URL → `Synced=False` mit 401/403 (Task 3 Step 5).
- `Roles` mit `exhaustive: true` würde `default-roles-master` vom Admin entfernen → `exhaustive: false` (Task 3).

---

### Task 1: Crossplane und provider-keycloak (PR 1)

**Files:**
- Create: `infrastructure/base/helm-repository/crossplane.yaml` (HelmRepository `crossplane-stable`, `https://charts.crossplane.io/stable`, ns `flux-system`)
- Create: `infrastructure/base/apps/crossplane/{namespace.yaml,helm-release.yaml,networkPolicy.yaml,kustomization.yaml}`
- Create: `infrastructure/karibik/crossplane/kustomization.yaml` (nur `../../base/apps/crossplane`)
- Create: `infrastructure/karibik/crossplane-providers/{provider-keycloak.yaml,kustomization.yaml}`
- Modify: `clusters/karibik/infrastructure.yaml` (Kustomizations `crossplane`, `crossplane-providers`)
- Modify: `renovate.json` (Manager `crossplane` mit `managerFilePatterns: ["/infrastructure/.+\\.yaml$/"]`)

**Interfaces:**
- Produces: Namespace `crossplane-system`; Provider `provider-keycloak` (ServiceAccount-Label für Policies: `pkg.crossplane.io/provider: provider-keycloak`); CRDs `realm.keycloak.m.crossplane.io`, `user.keycloak.m.crossplane.io`, `role.keycloak.m.crossplane.io`, `keycloak.m.crossplane.io`; Flux-Kustomization `crossplane-providers` (dependsOn-Ziel für Task 3).

- [ ] **Step 1: Base schreiben.** `namespace.yaml` mit PSS-Labels wie `base/apps/hindsight/namespace.yaml`. `helm-release.yaml`: Chart `crossplane` Version `2.5.0`, Values: `resourcesCrossplane` und `resourcesRBACManager` requests 100m/256Mi limits 512Mi, `securityContextCrossplane`/`securityContextRBACManager` mit `runAsNonRoot`, `allowPrivilegeEscalation: false`, `readOnlyRootFilesystem: true`, plus Pod-`seccompProfile: RuntimeDefault` (Value-Namen gegen `helm show values crossplane-stable/crossplane --version 2.5.0` prüfen). `kustomization.yaml`: namespace `crossplane-system`, Ressourcen inkl. `../../ciliumNetworkPolicy`.
- [ ] **Step 2: Netz-Policies in `networkPolicy.yaml`** (alle im Namespace `crossplane-system`): Egress aller Pods zu `kube-apiserver` 6443; Egress `app: crossplane` zu `toFQDNs` `xpkg.crossplane.io`, `*.xpkg.crossplane.io`, `ghcr.io`, `pkg-containers.githubusercontent.com` Port 443 (mit DNS-Proxy-Regel nach Muster vorhandener `toFQDNs`-Policies im Repo, `grep -rn toFQDNs infrastructure`); Ingress auf Crossplane-Core und Provider-Pods Port 9443 von `kube-apiserver` und `remote-node`/`host` (Webhooks); Egress Provider-Pods (`pkg.crossplane.io/provider: provider-keycloak`) zu `app: keycloak, app.kubernetes.io/component: server` im Namespace `keycloak` Port 8080.
- [ ] **Step 3: Provider.** `provider-keycloak.yaml`: `DeploymentRuntimeConfig` `provider-keycloak` (Pod-securityContext `runAsNonRoot`, `seccompProfile: RuntimeDefault`; Container `package-runtime` mit `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`, requests 100m/256Mi, limit 512Mi) und `Provider` `provider-keycloak`, `package: xpkg.crossplane.io/crossplane-contrib/provider-keycloak:v3.3.1`, `runtimeConfigRef.name: provider-keycloak`.
- [ ] **Step 4: Flux-Kustomizations** in `clusters/karibik/infrastructure.yaml` (nach `keycloak-beg` einfügen, Kommentar mit Verweis auf Design-Doc): `crossplane` (path `./infrastructure/karibik/crossplane`, healthCheck HelmRelease `crossplane`/`crossplane-system`) und `crossplane-providers` (dependsOn `crossplane`, healthCheck `pkg.crossplane.io/v1 Provider provider-keycloak`, timeout 10m).
- [ ] **Step 5: Lokal prüfen.**
  Run: `kubectl kustomize infrastructure/karibik/crossplane >/dev/null && kubectl kustomize infrastructure/karibik/crossplane-providers >/dev/null && flux build kustomization crossplane --path ./infrastructure/karibik/crossplane --kustomization-file ./clusters/karibik/infrastructure.yaml --dry-run >/dev/null`
  Expected: kein Fehler. Commit, Push, PR öffnen.
- [ ] **Step 6: Nach Merge im Cluster prüfen.**
  Run: `kubectl --context karibik get provider provider-keycloak` → `INSTALLED True`, `HEALTHY True`; `kubectl --context karibik get crd | grep -c keycloak.m.crossplane.io` → > 0; `kubectl --context karibik -n crossplane-system top pods` → Werte notieren. Bei Problemen `hubble observe -n crossplane-system --verdict DROPPED`.

### Task 2: Keycloak-Instanz `id`, Test-Instanz `keycloak` entfernen (PR 2)

**Files:**
- Create: `infrastructure/karibik/cloudnative-pg-cluster/secrets/keycloak-id-encrypted.env` (`username=keycloak-id`, `password=<zufällig, 32 Zeichen>`)
- Modify: `infrastructure/karibik/cloudnative-pg-cluster/{cluster.yaml,database.yaml,kustomization.yaml}` (Rolle `keycloak-id`, Database `keycloak-id`, Secret `keycloak-id-secret`; Database `keycloak` auf `ensure: absent` mit Kommentar wie bei apicurio)
- Create: `infrastructure/karibik/keycloak-id/{keycloak.yaml,ingress.yaml,secrets-encrypted.yaml,kustomization.yaml}`
- Modify: `infrastructure/karibik/keycloak/kustomization.yaml` (`keycloak.yaml`, `ingress.yaml`, secretGenerator `keycloak-db` entfernen; Dateien löschen; Kommentar: Kustomization trägt nur noch Namespace-Policies)
- Modify: `clusters/karibik/infrastructure.yaml` (Kustomization `keycloak`: healthCheck StatefulSet `keycloak` entfernen, Kommentar anpassen; neue Kustomization `keycloak-id`)
- Modify: `docs/clusters/gitops-karibik.md` (Abschnitt 4c: Hinweis Neuaufbau statt Migration, Verweis auf Design-Doc)

**Interfaces:**
- Produces: Keycloak-CR `id`, Service `id-service:8080` im Namespace `keycloak`; Secret `id-admin` (Keys `client-id`, `client-secret`) mit master-Realm-Service-Account; Flux-Kustomization `keycloak-id`.

- [ ] **Step 1: CNPG.** Rolle `keycloak-id` (`login: true`, `passwordSecret: keycloak-id-secret`) und Database `keycloak-id` (owner `keycloak-id`) analog `beg-keycloak`; `keycloak` → `ensure: absent`. Die Rolle `keycloak` bleibt vorerst (separater Aufräumschritt nach dem Drop).
- [ ] **Step 2: Instanz.** `keycloak.yaml` als Kopie von `keycloak-beg/keycloak.yaml` mit: `name: id`, `database: keycloak-id`, Secret `keycloak-id-db`, `hostname: https://id.hummler.com`, `bootstrapAdmin.service.secret: id-admin`, `features.enabled` weglassen, Ressourcen 250m/768Mi, Limit 1/1Gi. `ingress.yaml`: Host `id.hummler.com`, Service `id-service:8080`, TLS-Secret `id-keycloak-tls`, Issuer `letsencrypt-prod`. `secrets-encrypted.yaml`: Secret `id-admin` (ns `keycloak`, `client-id: crossplane`, `client-secret: <zufällig, 40 Zeichen>`), mit `sops --encrypt --in-place`. `kustomization.yaml`: namespace `keycloak`, Ressourcen + `../../base/ciliumNetworkPolicy/allow-acme.yaml`? Nein – `allow-acme` ist im Namespace schon über `karibik/keycloak` vorhanden; nicht doppelt einbinden (Build-Fehler "already registered id" vermeiden). secretGenerator `keycloak-id-db` aus `../cloudnative-pg-cluster/secrets/keycloak-id-encrypted.env`.
- [ ] **Step 3: Flux.** Kustomization `keycloak-id` (dependsOn `keycloak-operator`, `cloudnative-pg-cluster`, `cert-manager`, `traefik`, `keycloak`; sops-Decryption; healthCheck StatefulSet `id`/`keycloak`). `keycloak`: StatefulSet-healthCheck raus.
- [ ] **Step 4: Lokal prüfen.**
  Run: `kubectl kustomize infrastructure/karibik/keycloak-id >/dev/null && kubectl kustomize infrastructure/karibik/keycloak >/dev/null && kubectl kustomize infrastructure/karibik/cloudnative-pg-cluster >/dev/null`
  Expected: kein Fehler (Secrets bleiben verschlüsselt, `kubectl kustomize` schlägt bei SOPS-env nicht fehl). `grep -rn "keycloak-service\|auth.karibik" infrastructure/karibik` → nur erwartete Treffer (keine mehr in `karibik/keycloak`). Commit, Push, PR.
- [ ] **Step 5: Nach Merge prüfen.**
  Run: `kubectl --context karibik -n keycloak get keycloak id -o jsonpath='{.status.conditions}'` → `Ready=True`, kein `HasErrors`; `curl -s https://id.hummler.com/realms/master/.well-known/openid-configuration | jq -r .issuer` → `https://id.hummler.com/realms/master`; `kubectl --context karibik -n keycloak get keycloak` → `keycloak` nicht mehr vorhanden, `beg`/`pro-makler` unverändert Ready; `kubectl --context karibik -n cnpg-cluster get database keycloak -o jsonpath='{.status.applied}'` → DB entfernt.

### Task 3: Realm `hummler` und Admin-User per Crossplane (PR 3)

**Files:**
- Create: `infrastructure/karibik/keycloak-id-config/{namespace.yaml,provider-config.yaml,provider-secret-encrypted.yaml,realm-hummler.yaml,admin-user.yaml,admin-user-secrets-encrypted.yaml,kustomization.yaml}`
- Modify: `clusters/karibik/infrastructure.yaml` (Kustomization `keycloak-id-config`)
- Modify: `docs/clusters/gitops-karibik.md` (neuer Abschnitt: Keycloak `id`, Crossplane, wie Realm/Clients/User ergänzt werden, Login-Ablauf)
- Modify: `CLAUDE.md` (Deployed Applications: Crossplane, Keycloak `id.hummler.com`)

**Interfaces:**
- Consumes: Task 1 CRDs/Provider; Task 2 Service `id-service.keycloak:8080` und Werte aus Secret `id-admin`.
- Produces: `ProviderConfig` `keycloak-id` (ns `keycloak-id-config`), Realm-Ressource `hummler` (Label `keycloak.hummler.com/realm: hummler`) für spätere Clients/IdP.

- [ ] **Step 1: Namespace + Zugang.** Namespace `keycloak-id-config` (PSS restricted, keine Pods). `provider-secret-encrypted.yaml`: Secret `keycloak-id-credentials`, Key `credentials` = JSON `{"client_id":"crossplane","client_secret":"<Wert aus id-admin>","url":"http://id-service.keycloak:8080","base_path":"","realm":"master"}`. `provider-config.yaml`: `apiVersion: keycloak.m.crossplane.io/v1beta1`, `kind: ProviderConfig`, name `keycloak-id`, `spec.credentialsSecretRef: {name: keycloak-id-credentials, key: credentials}` (Feldnamen nach Task 1 mit `kubectl explain providerconfigs.keycloak.m.crossplane.io.spec` bestätigen).
- [ ] **Step 2: Realm.** `realm-hummler.yaml`: `realm.keycloak.m.crossplane.io/v1alpha2` `Realm` `hummler`; `forProvider`: `realm: hummler`, `enabled: true`, `displayName: Hummler`, `loginWithEmailAllowed: true`, `registrationAllowed: false`, `resetPasswordAllowed: false`, `sslRequired: external`, `securityDefenses.bruteForceDetection` mit `maxLoginFailures: 10`, `failureResetTimeSeconds: 43200`; `providerConfigRef.name: keycloak-id`, `deletionPolicy: Orphan`, `managementPolicies` laut Global Constraints. Form von `securityDefenses` (Objekt oder Liste) per `kubectl explain` prüfen.
- [ ] **Step 3: Admin.** `admin-user-secrets-encrypted.yaml`: Secret `hummli-initial-password` (Key `password`, zufällig 24 Zeichen; Manuel bekommt den Wert per `sops -d`). `admin-user.yaml`:
  - `role.keycloak.m.crossplane.io/v1alpha1` `Role` `master-admin`: `forProvider: {realmId: master, name: admin}`, `managementPolicies: ["Observe"]` (Provider findet die eingebaute Rolle über realm_id+name).
  - `user.keycloak.m.crossplane.io/v1alpha2` `User` `hummli`: `realmId: master`, `username: hummli`, `email: manuel.hummler@gmail.com`, `emailVerified: true`, `firstName: Manuel`, `lastName: Hummler`, `enabled: true`, `initialPassword: {temporary: true, valueSecretRef: {name: hummli-initial-password, key: password}}` (Liste oder Objekt per `kubectl explain`), `deletionPolicy: Orphan`, managementPolicies wie Global Constraints.
  - `user.keycloak.m.crossplane.io/v1alpha1` `Roles` `hummli-roles`: `realmId: master`, `userIdRef.name: hummli`, `roleIdsRefs: [{name: master-admin}]`, `exhaustive: false`.
  Alle mit `providerConfigRef.name: keycloak-id`.
- [ ] **Step 4: Flux + Doku.** Kustomization `keycloak-id-config` (dependsOn `crossplane-providers`, `keycloak-id`; sops; healthChecks: `realm.keycloak.m.crossplane.io/v1alpha2 Realm hummler` und `user.keycloak.m.crossplane.io/v1alpha2 User hummli` im Namespace `keycloak-id-config`). Doku-Abschnitt und CLAUDE.md-Zeile.
  Run: `kubectl kustomize infrastructure/karibik/keycloak-id-config >/dev/null` → kein Fehler. Commit, Push, PR.
- [ ] **Step 5: Nach Merge prüfen.**
  Run: `kubectl --context karibik -n keycloak-id-config get managed` → alle `SYNCED True`, `READY True`; `curl -s https://id.hummler.com/realms/hummler/.well-known/openid-configuration | jq -r .issuer` → `https://id.hummler.com/realms/hummler`. Manuel: Login `https://id.hummler.com/admin/` als `hummli`, Pflicht-Passwortwechsel. Drift-Test: Anzeigename des Realms in der Konsole ändern → nach ≤10 min wieder `Hummler`. `Roles` prüfen: Admin hat weiterhin `default-roles-master` und `admin`.
