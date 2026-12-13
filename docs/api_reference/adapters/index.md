---
title: Adapters
description: Overview of all available ArchiPy adapter integrations.
---

# Adapters

The `archipy.adapters` namespace contains **ports** (contracts) and **adapters** (implementations).
Database adapters share the [SQLAlchemy ports](base.md#ports). Redis also ships [test doubles](redis.md#mocks).
See the [adapter tutorials](../../tutorials/adapters/index.md) for connection setup and examples.

## Submodules

A comma joins extras in a single install, as in `uv add "archipy[postgres,sqlalchemy]"`.
The `aiosqlite` extra includes both SQLite adapters. See [Installation](../../getting-started/installation.md)
for dependency details. **Both** means synchronous and asynchronous clients. A dash means no bundled mock.

| API | Extras for `archipy[...]` | Settings class | Mode | Test double |
|---|---|---|---|---|
| [Base SQLAlchemy](base.md) | `sqlalchemy` or `sqlalchemy-async` (async) | [`SQLAlchemyConfig`](../configs.md#archipy.configs.config_template.SQLAlchemyConfig) | Both | — |
| [Redis](redis.md) | `redis` | [`RedisConfig`](../configs.md#archipy.configs.config_template.RedisConfig) | Both | [Redis mocks](redis.md#mocks) · `fakeredis` |
| [PostgreSQL](postgres.md) | `postgres,sqlalchemy` or `postgres,sqlalchemy-async` (async) | [`PostgresSQLAlchemyConfig`](../configs.md#archipy.configs.config_template.PostgresSQLAlchemyConfig) | Both | — |
| [MySQL](mysql.md) | `mysql,sqlalchemy` or `mysql-async` (async) | [`MySQLSQLAlchemyConfig`](../configs.md#archipy.configs.config_template.MySQLSQLAlchemyConfig) | Both | — |
| [SQLite](sqlite.md) | `aiosqlite` | [`SQLiteSQLAlchemyConfig`](../configs.md#archipy.configs.config_template.SQLiteSQLAlchemyConfig) | Both | — |
| [StarRocks](starrocks.md) | `starrocks,sqlalchemy` or `starrocks-async` (async) | [`StarRocksSQLAlchemyConfig`](../configs.md#archipy.configs.config_template.StarRocksSQLAlchemyConfig) | Both | — |
| [Kafka](kafka.md) | `kafka` | [`KafkaConfig`](../configs.md#archipy.configs.config_template.KafkaConfig) | Both (sync admin) | — |
| [Keycloak](keycloak.md) | `keycloak` | [`KeycloakConfig`](../configs.md#archipy.configs.config_template.KeycloakConfig) | Both | — |
| [MinIO](minio.md) | `minio` | [`MinioConfig`](../configs.md#archipy.configs.config_template.MinioConfig) | Sync | — |
| [ScyllaDB](scylladb.md) | `scylladb` | [`ScyllaDBConfig`](../configs.md#archipy.configs.config_template.ScyllaDBConfig) | Both | — |
| [Elasticsearch](elasticsearch.md) | `elasticsearch` or `elasticsearch-async` (async) | [`ElasticsearchConfig`](../configs.md#archipy.configs.config_template.ElasticsearchConfig) | Both | — |
| [Temporal](temporal.md) | `temporalio` | [`TemporalConfig`](../configs.md#archipy.configs.config_template.TemporalConfig) | Async | — |
| [Vault](vault.md) | `vault` | [`VaultConfig`](../configs.md#archipy.configs.config_template.VaultConfig) | Sync | — |
| [Email](email.md) | Core package | [`EmailConfig`](../configs.md#archipy.configs.config_template.EmailConfig) | Sync | — |
| [Payment gateways](payment_gateways.md) | `parsian-ipg`, `parsian-ipg-async` or `saman-ipg` | [`ParsianShaparakConfig`](../configs.md#archipy.configs.config_template.ParsianShaparakConfig) or [`SamanShaparakConfig`](../configs.md#archipy.configs.config_template.SamanShaparakConfig) | Both | — |

## Source Code

The [core package](https://github.com/SyntaxArc/ArchiPy/tree/master/archipy/adapters) contains the SQLAlchemy
base and email adapter. [Workspace packages](https://github.com/SyntaxArc/ArchiPy/tree/master/packages)
supply the other integrations under the same Python namespace.

## API Stability

| Adapter          | Status    | Notes            |
|------------------|-----------|------------------|
| Base SQLAlchemy  | 🟢 Stable | Production-ready |
| Redis            | 🟢 Stable | Production-ready |
| PostgreSQL       | 🟢 Stable | Production-ready |
| MySQL            | 🟢 Stable | Production-ready |
| SQLite           | 🟢 Stable | Production-ready |
| StarRocks        | 🟡 Beta   | API may change   |
| Kafka            | 🟢 Stable | Production-ready |
| Keycloak         | 🟢 Stable | Production-ready |
| MinIO            | 🟢 Stable | Production-ready |
| ScyllaDB         | 🟢 Stable | Production-ready |
| Elasticsearch    | 🟢 Stable | Production-ready |
| Temporal         | 🟢 Stable | Production-ready |
| Vault            | 🟢 Stable | Production-ready |
| Email            | 🟢 Stable | Production-ready |
| Payment Gateways | 🟢 Stable | Production-ready |
