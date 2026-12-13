---
title: PostgreSQL
description: API reference for the PostgreSQL adapter session managers and adapters.
---

# PostgreSQL

The `postgres/sqlalchemy` adapter provides a PostgreSQL-specific SQLAlchemy integration, including a concrete adapter,
session manager, and session manager registry that extend the base SQLAlchemy components.

[PostgreSQL tutorial](../../tutorials/adapters/postgres.md) · [`PostgresSQLAlchemyConfig`](../configs.md#archipy.configs.config_template.PostgresSQLAlchemyConfig)
· [Shared ports and transactions](base.md)

## Session Managers

PostgreSQL-specific session manager handling connection pooling and lifecycle for PostgreSQL databases.

::: archipy.adapters.postgres.sqlalchemy.session_managers

## Session Manager Registry

Registry for PostgreSQL session manager instances.

::: archipy.adapters.postgres.sqlalchemy.session_manager_registry

## Adapters

Concrete PostgreSQL adapter built on top of the base SQLAlchemy adapter with PostgreSQL-specific configuration.

::: archipy.adapters.postgres.sqlalchemy.adapters
