---
title: Tutorials
description: Connect integrations, build application features, and operate ArchiPy services.
---

# Tutorials

New to ArchiPy? The [Quickstart](../getting-started/quickstart.md) builds a Redis-backed CLI.
For a first exercise without a server, start with configuration. Each guide below runs independently
in a Python 3.14+ project.

## Start here

| Tutorial | What you can check | Requires |
|---|---|---|
| [Load application settings](config_management.md) | Change the page limit and see the SQL count threshold follow it | Core package |
| [Serve MCP tools (beta)](mcp.md) | Share one REST handler across two MCP servers with different scopes | `archipy[fastapi,mcp,keycloak]` and Keycloak |
| [Cache a function](cache.md) | Make three calls and see only two computations | `archipy[cache]` |
| [Save a user in SQLite](adapters/sqlite.md) | Read a committed change and roll back a duplicate insert | `archipy[aiosqlite]` |
| [Expire a Redis key](adapters/redis.md#basic-usage) | Read a TTL and confirm deletion with either client | `archipy[redis]` and Redis |

For other integrations, check the [adapter installation table](../api_reference/adapters/index.md#submodules).
For a specific class or method, use the [API reference](../api_reference/index.md#common-lookups).

## Integrations { #adapters }

### Databases and search

- [PostgreSQL](adapters/postgres.md), [MySQL](adapters/mysql.md), and [SQLite](adapters/sqlite.md) for relational data
- [SQLAlchemy Search Totals](adapters/sqlalchemy.md) for paginated results with total counts
- [StarRocks](adapters/starrocks.md) for analytics and [ScyllaDB](adapters/scylladb.md) for wide-column storage
- [Elasticsearch](adapters/elasticsearch.md) for indexing and [Elasticsearch patterns](adapters/elasticsearch_patterns.md)
  for application-level search

### Caches, files, and secrets

- [Redis](adapters/redis.md) for caching and pub/sub
- [MinIO](adapters/minio.md) for object storage and presigned URLs
- [Vault](adapters/vault.md) for application secrets

### Messaging, workflows, and external services

- [Kafka](adapters/kafka.md) for event streams and [Temporal](adapters/temporal.md) for workflows
- [Keycloak](adapters/keycloak.md) for authentication and authorization
- [Email](adapters/email.md) for outbound messages
- [Payment Gateways](adapters/payment_gateways.md) for Parsian and Saman payments

## Application patterns

### Configuration

[Configuration Management](config_management.md) covers environment variables and validated settings.

### Dependency Injection

[Dependency Injection](dependency_injection.md) shows how to wire adapters into application logic.

### Helpers

- [Decorators](helpers/decorators.md) for retry, timeout, cache, and transaction behavior
- [Interceptors](helpers/interceptors.md) for gRPC exception handling and rate limits
- [Metaclasses](helpers/metaclasses.md) for singleton construction
- [Utilities](helpers/utils.md) for dates, JWTs, passwords, and files

### Models

[Protobuf DTOs](models/protobuf_dtos.md) shows how to convert between Pydantic and Protocol Buffers.

### Error Handling

[Error Handling](error_handling.md) covers domain exceptions and preserving underlying error context.

### Testing

[BDD Testing](testing_strategy.md) pairs Behave scenarios with real services through testcontainers.

## Operations

- [Caching](cache.md) for in-process TTL caches
- [Scheduler](scheduler.md) for APScheduler jobs
- [Health Checks and Shutdown](health_checks.md) for readiness checks and graceful shutdown

[Operating a User Service](production.md) covers pool sizing, retries, graceful shutdown and troubleshooting.

### Observability

- [Observability](observability.md) for OpenTelemetry traces, metrics, and logs
- [Pydantic AI](pydantic_ai.md) for agent telemetry

## See Also

- [API Reference](../api_reference/index.md) for adapter and helper signatures
- [Concepts](../getting-started/concepts.md) for ArchiPy’s application layers and import rules
