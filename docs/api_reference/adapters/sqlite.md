---
title: SQLite
description: API reference for the SQLite adapter session managers and adapters.
---

# SQLite

The `sqlite/sqlalchemy` adapter provides a SQLite-specific SQLAlchemy integration suitable for development, testing, and
lightweight production workloads.

[SQLite tutorial](../../tutorials/adapters/sqlite.md) · [`SQLiteSQLAlchemyConfig`](../configs.md#archipy.configs.config_template.SQLiteSQLAlchemyConfig)
· [Shared ports and transactions](base.md)

## Session Managers

SQLite-specific session manager handling file-based and in-memory database connections.

::: archipy.adapters.sqlite.sqlalchemy.session_managers

## Session Manager Registry

Registry for SQLite session manager instances.

::: archipy.adapters.sqlite.sqlalchemy.session_manager_registry

## Adapters

Concrete SQLite adapter built on the base SQLAlchemy adapter with SQLite-specific configuration.

::: archipy.adapters.sqlite.sqlalchemy.adapters
