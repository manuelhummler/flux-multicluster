# Cluster- & Node-Übersicht

Dokumentation der Kubernetes-Cluster und der zugrunde liegenden Hetzner-Infrastruktur.

## Cluster

| Cluster        | Beschreibung                                                                 | Status                          |
| -------------- | --------------------------------------------------------------------------- | ------------------------------- |
| `captain-kube` | Ursprünglich Single-Node. Alle Apps nach karibik umgezogen, Server am 2026-12-21 neu installiert (jetzt `sparrow-kube`), Flux-Konfiguration aus dem Repo entfernt. | Aufgelöst |
| `karibik` (Hetzner 3-Node) | Cluster aus 3 Nodes (barbossa, gibbs, sparrow), Flux-Pfad `clusters/karibik`. | In Betrieb |

> **Hinweis:** Die `gotk-*.yaml`-Dateien unter `clusters/*/flux-system/` werden von Flux verwaltet und nicht manuell editiert.

## Nodes (Hetzner 3-Node-Cluster)

| Node           | Typ                | Öffentliche IP    | Private IP        | Rolle                       |
| -------------- | ------------------ | ----------------- | ----------------- | --------------------------- |
| `barbossa-kube`| Root-Server (groß) | `116.202.230.235` | `10.0.1.3/24` (VLAN) | Control-Plane + Worker (init) |
| `gibbs-kube`   | Cloud-Server       | `88.99.225.74`    | `10.0.0.2`        | Control-Plane + Worker (joined) |
| `sparrow-kube`| Root-Server (ex captain-kube) | `46.4.68.185` | `10.0.1.4/24` (VLAN) | Control-Plane + Worker (joined 2026-12-21) |

> Alle drei Nodes sind kombinierte Control-Plane-/Worker-Nodes (Taint entfernt, siehe Setup
> Schritt 11). Seit 2026-12-21 hat etcd 3 Member und übersteht den Ausfall eines Nodes.

## Hetzner-Netzwerk

| Ressource | Name          | Zweck                                    |
| --------- | ------------- | ---------------------------------------- |
| vSwitch      | `black-pearl` | Layer-2-Verbindung der Root-Server       |
| VLAN         | `tortuga`     | VLAN ID `4000`, Subnetz `10.0.0.0/16`, Gateway `10.0.1.1` |
| LoadBalancer | `fontaene-der-jugend`   | Public IP `142.132.246.190`. Balanced Control-Plane-Traffic (Port `6443`) auf `barbossa-kube` + `gibbs-kube` |

- Kein IPv6 im Cluster konfiguriert (einige Anwendungen unterstützen es nicht). Beide Nodes
  haben trotzdem eine globale IPv6 auf dem Public-Interface; die Host-Firewall blockt IPv6-Inbound.
- MTU im VLAN: `1400`.
- **Firewall:** Host-Firewall mit nftables auf jedem Node (Public-Interface dicht, privates
  Netz vertraut). Hetzner Cloud Firewall und Robot-Firewall werden bewusst **nicht** genutzt.
  Siehe [firewall-hetzner.md](firewall-hetzner.md).

### Kubernetes-Netzwerk

Bewusst außerhalb des Hetzner-Netzes (`10.0.0.0/16`) gewählt, um Kollisionen zu vermeiden:

| Zweck                    | Wert                |
| ------------------------ | ------------------- |
| Control-Plane-Endpoint   | `142.132.246.190:6443` (LoadBalancer `k8s-cp-lb`) |
| Service-Subnetz          | `172.20.0.0/16`     |
| Pod-Subnetz              | `172.22.0.0/16`     |
| DNS-Domain               | `cluster.local`     |

**OIDC-Auth** (kube-apiserver): Keycloak-Realm `alanda` unter
`https://keycloak.da-vinci.alanda.io/realms/alanda`, Client-ID `kube-apiserver`.

## Weiterführende Dokumentation

- [Node-Setup (Hetzner)](node-setup-hetzner.md) – Schritt-für-Schritt-Anleitung zum Aufsetzen eines Nodes.
- [GitOps-Setup & App-Migration (Karibik)](gitops-karibik.md) – Repo-Anbindung (FluxInstance), Phasenmodell und Phase 0 (SOPS/cluster-secrets, cert-manager, longhorn …).
- [Firewall-Konzept (Hetzner)](firewall-hetzner.md) – Host-Firewall (nftables) pro Node, Port-Referenz, Rollout mit Lockout-Schutz.
- [SSH-Zugang](ssh-zugang.md) – lokale `~/.ssh/config` mit Aliasen (`ssh barbossa`, `ssh gibbs`), Key-Setup.
