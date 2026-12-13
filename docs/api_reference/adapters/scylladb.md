---
title: ScyllaDB
description: API reference for the ScyllaDB adapter ports and implementations.
---

# ScyllaDB

The `scylladb` adapter provides integration with ScyllaDB (and Apache Cassandra) for high-throughput, low-latency
wide-column store operations.

[ScyllaDB tutorial](../../tutorials/adapters/scylladb.md) · [`ScyllaDBConfig`](../configs.md#archipy.configs.config_template.ScyllaDBConfig)

## Ports

Abstract port interface defining the ScyllaDB adapter contract.

::: archipy.adapters.scylladb.ports

## Adapters

Concrete ScyllaDB adapter implementing session management and query execution for ScyllaDB/Cassandra clusters.

::: archipy.adapters.scylladb.adapters
