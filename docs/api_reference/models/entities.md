---
title: Entities
description: API reference for ArchiPy domain model entities.
---

# Entities

`BaseEntity` supplies `created_at`. Each concrete entity declares its own primary key and exposes it
as `pk_uuid` using `sqlalchemy.orm.Synonym`. See the [SQLite example](../../tutorials/adapters/sqlite.md#basic-usage)
for a working model.

## Base Entities

Use `UpdatableEntity` for `updated_at` or `DeletableEntity` for the `is_deleted` flag.

::: archipy.models.entities.sqlalchemy.base_entities
