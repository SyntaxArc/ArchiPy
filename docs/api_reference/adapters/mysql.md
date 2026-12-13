---
title: MySQL
description: API reference for the MySQL adapter session managers and adapters.
---

# MySQL

The `mysql/sqlalchemy` adapter provides a MySQL-specific SQLAlchemy integration, including a concrete adapter,
session manager, and session manager registry that extend the base SQLAlchemy components.

[MySQL tutorial](../../tutorials/adapters/mysql.md) · [`MySQLSQLAlchemyConfig`](../configs.md#archipy.configs.config_template.MySQLSQLAlchemyConfig)
· [Shared ports and transactions](base.md)

## Session Managers

MySQL-specific session manager handling connection pooling and lifecycle for MySQL databases.

::: archipy.adapters.mysql.sqlalchemy.session_managers

## Session Manager Registry

Registry for MySQL session manager instances.

::: archipy.adapters.mysql.sqlalchemy.session_manager_registry

## Adapters

Concrete MySQL adapter built on top of the base SQLAlchemy adapter with MySQL-specific configuration.

::: archipy.adapters.mysql.sqlalchemy.adapters
