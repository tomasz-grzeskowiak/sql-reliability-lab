# SQL Server plus one thing: a /backups folder the server may write to.
# A named volume mounted there inherits this owner; without it the volume belongs to root.
FROM mcr.microsoft.com/mssql/server:2025-CU9-GDR1-ubuntu-24.04
USER root
RUN mkdir -p /backups && chown mssql:root /backups
USER mssql
