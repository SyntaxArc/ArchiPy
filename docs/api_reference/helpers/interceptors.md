---
title: Interceptors
description: API reference for ArchiPy helper interceptors.
---

# Interceptors

`archipy.helpers.interceptors.grpc` contains client and server base classes and server rate limits.
The [error helpers](errors.md#grpc) provide exception handling. For traces and metrics, see
[OpenTelemetry setup](../../tutorials/observability.md).

[Interceptor examples](../../tutorials/helpers/interceptors.md)

## gRPC

### Base classes { #base }

Abstract base classes for gRPC client and server interceptors.

::: archipy.helpers.interceptors.grpc.base.client_interceptor
    options:
      heading_level: 4

::: archipy.helpers.interceptors.grpc.base.server_interceptor
    options:
      heading_level: 4

### Exception handling { #exception }

The gRPC exception interceptor lives in `archipy.helpers.errors.grpc`; see [Errors](errors.md).

### Rate limiting { #rate_limit }

gRPC server interceptors that enforce decorator-declared Redis rate limits on servicer methods.

::: archipy.helpers.interceptors.grpc.rate_limit.grpc_rate_limit_interceptor
    options:
      heading_level: 4

::: archipy.helpers.interceptors.grpc.rate_limit.identifiers
    options:
      heading_level: 4
