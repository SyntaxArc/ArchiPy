---
title: Decorators
description: API reference for ArchiPy helper decorators.
---

# Decorators

The `helpers/decorators` subpackage provides function and class decorators for cross-cutting concerns including caching,
retry logic, deprecation, timing, tracing, and transaction management.

Import general-purpose decorators from `archipy.helpers.decorators`. The tracing and metrics decorators accept
both synchronous and asynchronous functions.

[Decorator examples](../../tutorials/helpers/decorators.md)

## Cache

`ttl_cache` stores results in process. Install `archipy[cache]`. See [Caching](../../tutorials/cache.md)
for key construction, async calls and invalidation.

::: archipy.helpers.decorators.ttl_caching

## Retry

Decorator that automatically retries a failing function call with configurable backoff strategies.

::: archipy.helpers.decorators.retry_policy

## Timeout

Decorator that enforces a maximum execution time on a function call.

::: archipy.helpers.decorators.timeout_limit

## Timing

Decorator that measures and records the execution time of a function.

::: archipy.helpers.decorators.timing_log

## Tracing

OpenTelemetry span decorators for functions and classes (`trace_span`, `trace_root`, `trace_class`).

::: archipy.helpers.decorators.tracing

## Metrics

OpenTelemetry metrics decorators for duration histograms and call counters (`measure_duration`, `count_calls`). Both
accept synchronous and asynchronous functions.

::: archipy.helpers.decorators.metrics

## Singleton

Decorator that ensures a class is instantiated only once throughout the application lifecycle.

::: archipy.helpers.decorators.singleton_class

## SQLAlchemy Atomic

Import the atomic decorators from `archipy.adapters.base.sqlalchemy.atomic`.
[Base SQLAlchemy](../adapters/base.md#atomic-transaction-decorators) documents the database-specific variants.

## Deprecation Warnings

Decorator that emits a deprecation warning when a decorated function or class is used.

::: archipy.helpers.decorators.deprecation_warnings

## Deprecation Exception

Decorator that raises an exception when a deprecated function or class is called.

::: archipy.helpers.decorators.deprecation_exception

## gRPC Rate Limit

Decorator that declares per-RPC rate-limit windows on gRPC servicer methods. Read by
`GrpcServerRateLimitInterceptor` and `AsyncGrpcServerRateLimitInterceptor`.

::: archipy.helpers.decorators.grpc_rate_limit_window
