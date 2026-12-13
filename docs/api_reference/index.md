---
title: API Reference
description: Public ArchiPy APIs by package, including adapters, configuration, helpers, and models.
---

# API Reference

Look up a signature, return type or exception by Python module. The heading above each group gives the import
path. For setup and runnable examples, start with the [tutorials](../tutorials/index.md).

<button type="button" class="docs-find" hidden>Search documentation</button>

Search for a class such as `RedisAdapter` or a method such as `execute_search_query`.
For a task, start with [cache invalidation](../tutorials/cache.md),
[transaction boundaries](adapters/base.md) or [troubleshooting](../tutorials/production.md#troubleshooting).

## Common lookups

| Symbol | Related API |
|---|---|
| [`BaseConfig.set_global`](configs.md#archipy.configs.base_config.BaseConfig.set_global) | [Configuration templates](configs.md#config-templates) |
| [`RedisAdapter`](adapters/redis.md#archipy.adapters.redis.adapters.RedisAdapter) | [Async client](adapters/redis.md#archipy.adapters.redis.adapters.AsyncRedisAdapter) and [search handles](adapters/redis.md#search-adapters) |
| [`execute_search_query`](adapters/base.md#archipy.adapters.base.sqlalchemy.sync_adapter.BaseSQLAlchemyAdapter.execute_search_query) | [Pagination](models/dtos.md#pagination-dto), [sorting](models/dtos.md#sort-dto) and [totals](models/dtos.md#search-output-dto) |
| [`AppUtils`](helpers/utils.md#archipy.helpers.utils.app_utils.AppUtils) | [FastAPI and gRPC settings](configs.md#web-framework-configs) |
| [`ttl_cache`](helpers/decorators.md#archipy.helpers.decorators.ttl_caching.ttl_cache) | [Cache invalidation](helpers/decorators.md#archipy.helpers.decorators.ttl_caching.CachedFunction.clear_cache) |
| [`BaseError`](models/errors.md#base-error) | [FastAPI responses](helpers/errors.md#fastapi) and [gRPC status codes](helpers/errors.md#grpc) |

## Core Modules

<div class="grid cards docs-entry-grid docs-api-grid" markdown="1">
<div class="card" markdown="1">

### Adapters

Ports and implementations for external services.

- [Adapter overview](adapters/index.md) and [Base SQLAlchemy](adapters/base.md)
- [PostgreSQL](adapters/postgres.md), [MySQL](adapters/mysql.md), [SQLite](adapters/sqlite.md), [StarRocks](adapters/starrocks.md), [ScyllaDB](adapters/scylladb.md)
- [Redis](adapters/redis.md), [Elasticsearch](adapters/elasticsearch.md), [MinIO](adapters/minio.md)
- [Kafka](adapters/kafka.md), [Temporal](adapters/temporal.md), [Email](adapters/email.md)
- [Keycloak](adapters/keycloak.md), [Vault](adapters/vault.md), [Payment Gateways](adapters/payment_gateways.md)

</div>
<div class="card" markdown="1">

### Configs

[Configuration classes](configs.md) for application settings and adapter connections.

</div>
<div class="card" markdown="1">

### Helpers

[Helper overview](helpers/index.md) and APIs for common application concerns.

- [Decorators](helpers/decorators.md), [Interceptors](helpers/interceptors.md), [Metaclasses](helpers/metaclasses.md)
- [Errors](helpers/errors.md) and [Utilities](helpers/utils.md)

</div>
<div class="card" markdown="1">

### Models

[Model overview](models/index.md) and types shared across application layers.

- [DTOs](models/dtos.md), [Entities](models/entities.md), [Errors](models/errors.md), [Types](models/types.md)

</div>
</div>

## Source Code Organization

Core APIs live in `archipy/`. Optional adapters live in workspace packages under `packages/` and use the
`archipy.adapters` namespace. See [Project Structure](../getting-started/project_structure.md) for the application layout.

## API Stability

ArchiPy follows semantic versioning. Stable APIs are covered by that policy. Beta APIs can change significantly and alpha
APIs are experimental. See the [Changelog](../community/changelog/index.md) for changes between versions.

## Contributing

See the [Contributing Guide](../community/contributing.md) for development setup and documentation changes.
