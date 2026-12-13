---
title: DTOs
description: API reference for ArchiPy Data Transfer Objects.
---

# DTOs

The `models/dtos` subpackage contains Pydantic `BaseModel` data transfer objects used for API request/response shapes,
pagination, sorting, search, and email payloads.

## Base DTOs

Base DTO classes providing common fields and validators inherited by domain-specific DTOs.

::: archipy.models.dtos.base_dtos
    options:
      show_source: false

## Base Protobuf DTO

Convert between Pydantic models and gRPC messages with [Protobuf DTOs](../../tutorials/models/protobuf_dtos.md).

::: archipy.models.dtos.base_protobuf_dto
    options:
      show_source: false

## Pagination DTO

`PaginationDTO` uses one-based pages. The default page size is 10 and the maximum is 100.
The offset is `(page - 1) * page_size`. The page depth limit applies to `page * page_size`.

::: archipy.models.dtos.pagination_dto
    options:
      show_source: false

## Sort DTO

`SortDTO` accepts a column name or enum member and a [sort order](types.md#sort-order-type).
It defaults to `created_at` in descending order.

::: archipy.models.dtos.sort_dto
    options:
      show_source: false

## Search Input DTO

DTO for structured search input combining filter, sort, and pagination parameters.

::: archipy.models.dtos.search_input_dto
    options:
      show_source: false

## Search Output DTO

`SearchOutputDTO` flags totals above the configured threshold. `ExactSearchOutputDTO` always reports
`total_count_estimated=False`. See [SQLAlchemy Search Totals](../../tutorials/adapters/sqlalchemy.md).

::: archipy.models.dtos.search_output_dto
    options:
      show_source: false

## Range DTOs

DTOs for expressing numeric and date range filters in queries.

::: archipy.models.dtos.range_dtos
    options:
      show_source: false

## Email DTOs

Attachment metadata, content and size limits for [email delivery](../adapters/email.md).

::: archipy.models.dtos.email_dtos
    options:
      show_source: false

## Rate Limit Window DTO

DTO for a single rate-limit tier: maximum calls within a time window.

::: archipy.models.dtos.rate_limit_window_dto
    options:
      show_source: false

## RediSearch DTOs

DTOs for RediSearch index schemas, document upserts, queries, aggregations, and normalized search results.

::: archipy.models.dtos.redis.search
    options:
      show_source: false

## Keycloak DTOs

Pydantic DTOs for the Keycloak adapter: admin API representations (users, groups, roles, clients, organizations,
authorization, authentication flows), UMA payloads, and OpenID Connect token, userinfo and claims responses. Response
DTOs keep unknown fields; request DTOs reject them.

::: archipy.models.dtos.keycloak
    options:
      show_source: false

## Payment DTOs

The [payment gateways](../adapters/payment_gateways.md) use separate request and response types.
Import from the module for your gateway, even when class names match.

::: archipy.models.dtos.parsian_ipg_dtos
    options:
      show_source: false

::: archipy.models.dtos.saman_ipg_dtos
    options:
      show_source: false

## Vault leases

Lease identifiers, duration and renewal information for the [Vault adapter](../adapters/vault.md).

::: archipy.models.dtos.vault_lease_dto
    options:
      show_source: false

## OpenTelemetry instruments

gRPC server metric instruments associated with a meter provider.

::: archipy.models.dtos.otel_dtos
    options:
      show_source: false
