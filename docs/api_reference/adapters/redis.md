---
title: Redis
description: API reference for the Redis adapter ports, adapters, RediSearch handles, and mocks.
---

# Redis

The `redis` adapter provides a complete Redis integration including the concrete adapter, its abstract port interface,
index-bound RediSearch handles, and a mock implementation for testing.

[Redis tutorial](../../tutorials/adapters/redis.md) · [`RedisConfig`](../configs.md#archipy.configs.config_template.RedisConfig)
· [Search DTOs](../models/dtos.md#redisearch-dtos)

## Ports

Abstract port interface defining the Redis adapter contract.

::: archipy.adapters.redis.ports

## Adapters

Concrete Redis adapter wrapping the Redis client with ArchiPy conventions for cache operations, pub/sub, and key-value
management.

::: archipy.adapters.redis.adapters

## Search Ports

Abstract port interfaces for index-bound RediSearch operations (sync and async).

::: archipy.adapters.redis.search_ports

## Search Adapters

Concrete RediSearch handle implementations, plus `pack_vector()` and `unpack_vector()` helpers for float32 vector
encoding. Supports `FLAT`, `HNSW`, and `SVS-VAMANA` vector indexes, KNN and `VECTOR_RANGE` queries, and runtime
tuning parameters including cluster `shard_k_ratio`.

::: archipy.adapters.redis.search

## Mocks

`RedisMock` and `AsyncRedisMock` use `fakeredis`. Install `archipy[redis,fakeredis]`.
See [BDD testing](../../tutorials/testing_strategy.md#testing-with-mock-adapters-when-a-mock-is-acceptable)
for the limits of an in-memory implementation.

::: archipy.adapters.redis.mocks
