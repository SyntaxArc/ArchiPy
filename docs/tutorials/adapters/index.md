---
title: Adapter Tutorials
description: Overview and index of all ArchiPy adapter tutorials.
---

# Adapter Tutorials

Use [SQLite](sqlite.md) for a first transaction without a server, or [Redis](redis.md)
to try a shared cache. The [adapter reference](../../api_reference/adapters/index.md#submodules)
compares sync and async support, test doubles and dependencies. It lists the extras and settings class for each integration.

## Before you connect

Each tutorial lists its install command. Run it in a Python 3.14+ project. For a remote service,
use a development instance and put the connection settings in your process environment or a local `.env` file.
Keep credentials out of version control.

Most examples use an adapter with no constructor arguments. Register settings once in your entry point
before constructing these adapters.

```python
from archipy.configs.base_config import BaseConfig

BaseConfig.set_global(BaseConfig())
```

If your application already registers a `BaseConfig` subclass, keep that instance.
See [Configuration Management](../config_management.md) for nested settings and overrides.

## Available Adapters

| Adapter                                 | Purpose                        | Example                                                   | API Reference                                           |
|-----------------------------------------|--------------------------------|-----------------------------------------------------------|---------------------------------------------------------|
| [Email](email.md)                       | Email sending interface        | Connect to SMTP servers for sending emails                | [API](../../api_reference/adapters/email.md)            |
| [Keycloak](keycloak.md)                 | Authentication & authorization | User management and access control with Keycloak          | [API](../../api_reference/adapters/keycloak.md)         |
| [Kafka](kafka.md)                       | Message streaming              | Event-driven architectures with Apache Kafka              | [API](../../api_reference/adapters/kafka.md)            |
| [MinIO](minio.md)                       | Object storage                 | S3-compatible object storage for files and documents      | [API](../../api_reference/adapters/minio.md)            |
| [Payment Gateways](payment_gateways.md) | Payment gateway                | Process online payments with Parsian & Saman              | [API](../../api_reference/adapters/payment_gateways.md) |
| [PostgreSQL](postgres.md)               | Database access                | SQLAlchemy integration for PostgreSQL                     | [API](../../api_reference/adapters/postgres.md)         |
| [MySQL](mysql.md)                       | Database access                | SQLAlchemy integration for MySQL                          | [API](../../api_reference/adapters/mysql.md)            |
| [SQLite](sqlite.md)                     | Database access                | SQLAlchemy integration for SQLite                         | [API](../../api_reference/adapters/sqlite.md)           |
| [StarRocks](starrocks.md)               | Database access                | SQLAlchemy integration for StarRocks                      | [API](../../api_reference/adapters/starrocks.md)        |
| [SQLAlchemy Search Totals](sqlalchemy.md) | Database access              | Exact and estimated totals for paginated searches | [API](../../api_reference/adapters/base.md)         |
| [ScyllaDB](scylladb.md)                 | NoSQL database                 | Wide-column store for ScyllaDB and Cassandra              | [API](../../api_reference/adapters/scylladb.md)         |
| [Elasticsearch](elasticsearch.md)       | Search & analytics             | Full-text search, document indexing, aggregations         | [API](../../api_reference/adapters/elasticsearch.md)    |
| [Elasticsearch patterns](elasticsearch_patterns.md) | Search | Build application queries and handle results | [API](../../api_reference/adapters/elasticsearch.md) |
| [Redis](redis.md)                       | Key-value store                | Caching, pub/sub, RediSearch vector/range/hybrid, cluster | [API](../../api_reference/adapters/redis.md)            |
| [Temporal](temporal.md)                 | Workflow orchestration         | Durable workflow execution and activity coordination      | [API](../../api_reference/adapters/temporal.md)         |
| [Vault](vault.md)                       | Secrets management             | KV v2 secrets, dynamic leases, transit encryption         | [API](../../api_reference/adapters/vault.md)            |

## Adapter Architecture

ArchiPy follows the ports and adapters pattern (hexagonal architecture):

```text
┌────────────────────────────────────────┐
│             Domain Logic               │
└───────────────────┬────────────────────┘
                    │ uses
┌───────────────────▼────────────────────┐
│                 Ports                  │
│          (Abstract Interfaces)         │
└───────────────────┬────────────────────┘
                    │ implemented by
┌───────────────────▼────────────────────┐
│                Adapters                │
│         (Concrete Implementations)     │
└───────────────────┬────────────────────┘
                    │ connects to
┌───────────────────▼────────────────────┐
│            External Systems            │
│   (Databases, APIs, Message Queues)    │
└────────────────────────────────────────┘
```

## Creating Custom Adapters

Start with the operations your application needs.

1. Define a port (abstract interface)
2. Implement the adapter class
3. Optionally create a mock implementation

See the [Concepts](../../getting-started/concepts.md) guide for more details on creating custom adapters.

## See Also

- [API Reference - Adapters](../../api_reference/adapters/index.md) - Full adapters API documentation
- [Tutorials Overview](../index.md) - Overview of all tutorials
