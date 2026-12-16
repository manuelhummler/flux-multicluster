Auf captain-kube gibt es keinen gemeinsamen CNPG-Cluster mehr (der fruehere `cnpg-cluster/postgres-cluster`
hielt nur die Datenbanken von apicurio-registry und apicurio-studio; beide wurden entfernt).

Hier liegt nur noch die StorageClass `longhorn-postgres-replica-storage`, die die hopps-Postgres-Cluster
(hopps-prod, hopps-dev, hopps-demo) verwenden. Nicht loeschen, solange diese Cluster laufen.
