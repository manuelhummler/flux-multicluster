# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

This is a FluxCD GitOps repository for managing Kubernetes infrastructure across multiple clusters. It follows the multi-cluster pattern with a base/overlay structure using Kustomize.

## Repository Structure

```
clusters/
  karibik/                # Cluster-specific Flux configuration (FluxInstance, path clusters/karibik)
    infrastructure.yaml   # Main orchestration file - defines deployment order
    hopps-*.yaml          # External app deployments from separate git repos

infrastructure/
  base/
    apps/                 # Reusable application definitions (HelmRelease, namespace, etc.)
    helm-repository/      # HelmRepository sources (flux-system namespace)
  karibik/                # Cluster-specific overlays and secrets
    .sops.yaml            # SOPS encryption rules for this cluster
```

## Key Patterns

### Adding a New Application

1. Create base definition in `infrastructure/base/apps/<app-name>/`:
   - `namespace.yaml` - Namespace resource
   - `helm-release.yaml` - HelmRelease with chart reference
   - `kustomization.yaml` - References helm-repository and local files

2. Add HelmRepository if needed in `infrastructure/base/helm-repository/`

3. Create cluster overlay in `infrastructure/karibik/<app-name>/`:
   - `kustomization.yaml` - References `../../base/apps/<app-name>`
   - Any cluster-specific patches or encrypted secrets

4. Add Kustomization entry in `clusters/karibik/infrastructure.yaml`:
   - Define `dependsOn` for deployment ordering
   - Add `healthChecks` for helm releases
   - Configure `decryption` if SOPS-encrypted secrets are used
   - Use `postBuild.substituteFrom` for variable substitution from cluster-secrets

### Secret Management

- Secrets are encrypted using SOPS with age encryption
- Encrypted files pattern: `*-encrypted.yaml` or `*-encrypted.env`
- Decrypted files are gitignored: `*decrypted.yaml`, `*decrypted.env`
- Age keys (`*.agekey`) are never committed
- Encryption rules defined in `infrastructure/karibik/.sops.yaml`

### Variable Substitution

Many Kustomizations use `postBuild.substituteFrom` referencing a `cluster-secrets` Secret for environment-specific values.

## Linting

MegaLinter runs daily via GitHub Actions (`.github/workflows/mega-linter.yml`):
- Disabled linters: JSON_JSONLINT, JSON_V8R, YAML_V8R, REPOSITORY_CHECKOV, REPOSITORY_DEVSKIM
- COPYPASTE and SPELL checks disabled
- KICS and Trivy security scanners run in warning mode

## Dependencies

Automated dependency updates via Renovate (`renovate.json`) for Flux infrastructure files.

## Deployed Applications

Key infrastructure components managed in this repo:
- **Networking**: Cilium (CNI), ingress-nginx
- **Storage**: Longhorn, MinIO
- **Databases**: PostgreSQL (postgres-operator + CloudNative-PG), MariaDB (mariadb-operator)
- **Security**: cert-manager, Keycloak, Vaultwarden, oauth2-proxy
- **Monitoring**: kube-prometheus-stack, loki-stack, metrics-server; karibik neu aufgebaut: kube-prometheus-stack, Loki + Alloy, Alarme per Telegram, Totmannschalter healthchecks.io, Grafana `grafana.karibik.hummler.com` über id.hummler.com, Hubble-UI (see `docs/clusters/gitops-karibik.md` section 4o)
- **Other**: Kubernetes Dashboard, Dependency-Track, Kimai (Apicurio Studio/Registry am 2026-12-16 entfernt)
- **Pro Makler**: production `promakler.hummler.com` (manifests in the GitLab repo `deployment/prod`, platform side here in `infrastructure/karibik/promakler-prod` + `clusters/karibik/promakler-prod.yaml`; promoted by image tag; see `docs/clusters/gitops-karibik.md` section 4r)
- **AI**: Hermes Agent (karibik only, `hermes.hummler.com`; see `docs/clusters/gitops-karibik.md` section 4e)
- **AI memory**: Hindsight (karibik only, `hindsight.hummler.com`, Postgres in CNPG; Hermes memory provider; one API key and Postgres schema per user via `StaticKeysTenantExtension`, second user `hoppler` reaches it from outside at `hindsight-hoppler.hummler.com`; claude.ai custom connector at `hindsight.hummler.com/mcp/hermes` via OAuth (Keycloak client `claude-hindsight`, oauth2-proxy `hindsight-mcp-auth`); see `docs/clusters/gitops-karibik.md` section 4g)
- **Identity**: Keycloak `id.hummler.com` (karibik only, Keycloak Operator; realm `hummler` and admin user managed declaratively via Crossplane + provider-keycloak in `infrastructure/karibik/keycloak-id-config`; see `docs/clusters/gitops-karibik.md` section 4m). Old Keycloak `auth.kube.hummler.com` on captain-kube scaled to 0 on 2026-12-17 (dtrack and oauth2-proxy moved to karibik, section 4n).
- **Dependency updates**: self-hosted Renovate (karibik only, CronJobs for GitHub + GitLab; see `docs/clusters/gitops-karibik.md` section 4f)
- **Static sites**: abi-ergebnisse (karibik only, `abi.hummler.com`, hinter Traefik Basic Auth; Image aus GitLab-CI in `registry.gitlab.com/hummli/abi-ergebnisse`; see `docs/clusters/gitops-karibik.md` section 4p)
- **Mail**: mail-mcp (karibik only, claude.ai custom connector at `mail-mcp.hummler.com/mcp` for an All-Inkl IMAP mailbox: read, search, save drafts, no sending; own stdlib Python script behind oauth2-proxy, Keycloak client `claude-mail`; see `docs/clusters/gitops-karibik.md` section 4q)
- **CI**: GitLab Runner (karibik only, group runner for gitlab.com `einfach-genossenschaft`, Kubernetes executor, concurrent 10; see `docs/clusters/gitops-karibik.md` section 4h) and Reposilite as Maven proxy/Gradle cache for CI jobs (incl. Jmix premium, monthly cleanup; section 4i)
