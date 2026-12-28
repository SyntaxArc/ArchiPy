---
title: Utils
description: API reference for ArchiPy utility functions.
---

# Utils

The `helpers/utils` subpackage provides utility classes with static methods for common operations including date/time
handling, string manipulation, file I/O, JWT tokens, passwords, TOTP, Keycloak integration, OpenTelemetry, and
application-level utilities.

[Utility examples](../../tutorials/helpers/utils.md)

## Base Utils

Base utility class providing foundational helpers shared across other utility classes.

::: archipy.helpers.utils.base_utils

## App Utils

`AppUtils` creates FastAPI apps, Uvicorn settings, gRPC servers and client channels.
See [Health Checks and Shutdown](../../tutorials/health_checks.md) for lifecycle examples.
See [Authenticated MCP tools (beta)](../../tutorials/helpers/utils.md#authenticated-mcp-tools) for per-path scopes and Keycloak authentication.

::: archipy.helpers.utils.app_utils

## Datetime Utils

Utilities for timezone-aware date and time operations with microsecond precision.

::: archipy.helpers.utils.datetime_utils

## String Utils

Normalize Persian text, mask contact details, convert digits and switch between snake case and camel case.

::: archipy.helpers.utils.string_utils

## String Utils Constants

Constants used by `string_utils` for character sets, patterns, and limits.

::: archipy.helpers.utils.string_utils_constants

## File Utils

Validate file names and create expiring download links.

::: archipy.helpers.utils.file_utils

## JWT Utils

Utilities for JWT generation, verification, and decoding with configurable signing algorithms and expiration.

::: archipy.helpers.utils.jwt_utils

## Password Utils

Utilities for secure password hashing, verification, generation, and strength validation with timing-attack protection.

::: archipy.helpers.utils.password_utils

## TOTP Utils

Generate secret keys and create or verify time-based one-time passwords.

::: archipy.helpers.utils.totp_utils

## Keycloak Auth Guards

The [Keycloak auth guards](../adapters/keycloak.md#auth-guards) live in `archipy.adapters.keycloak.auth`.

## OpenTelemetry Utils

`OtelUtils` manages providers, instrumentation, status mapping and gRPC client interceptors.
See [Observability](../../tutorials/observability.md) for setup.

::: archipy.helpers.utils.otel_utils

## Rate Limit Utils

Utilities for building rate-limit window DTOs and reading decorator metadata from gRPC servicer methods.

::: archipy.helpers.utils.rate_limit_utils
