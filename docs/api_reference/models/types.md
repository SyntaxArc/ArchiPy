---
title: Types
description: API reference for ArchiPy type definitions and enumerations.
---

# Types

The `models/types` subpackage contains enumerations and shared type definitions used across the domain layer and
adapters.

## Base Types

Foundational type definitions and base enumerations shared across the application.

::: archipy.models.types.base_types

## Email Types

Enumeration of email content types and delivery classifications.

::: archipy.models.types.email_types

## Language Type

Enumeration of supported language codes for internationalisation.

::: archipy.models.types.language_type

## Sort Order Type

Enumeration of sort order directions (ascending, descending).

::: archipy.models.types.sort_order_type

## Time Interval Unit Type

Enumeration of time interval units (seconds, minutes, hours, days) used in scheduling and rate limiting.

::: archipy.models.types.time_interval_unit_type

## RediSearch Types

Enumerations for RediSearch index document types, vector algorithms, and distance metrics.

::: archipy.models.types.redis_search_types

## Identity and ownership

[Keycloak guards](../adapters/keycloak.md#auth-guards) distinguish the actor making a request from the user or
organization that owns a resource.

::: archipy.models.types.actor_type

::: archipy.models.types.owner_type

::: archipy.models.types.keycloak_token_types

## Persian digits

::: archipy.models.types.persian_digit_type
