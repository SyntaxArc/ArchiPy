---
title: Errors
description: API reference for ArchiPy error handling helpers shared by FastAPI and gRPC.
---

# Errors

The `helpers/errors` subpackage turns exceptions into transport responses. `capture`, `validation` and `mapping` are
transport-agnostic; `fastapi` and `grpc` need the matching extra.

See [domain exceptions](../models/errors.md) for the exception hierarchy and
[error handling examples](../../tutorials/error_handling.md) for service integration.

## Capture

::: archipy.helpers.errors.capture

## Validation

::: archipy.helpers.errors.validation

## Mapping

::: archipy.helpers.errors.mapping

## FastAPI

::: archipy.helpers.errors.fastapi.handlers

::: archipy.helpers.errors.fastapi.openapi

::: archipy.helpers.errors.fastapi.response_dtos

## gRPC

::: archipy.helpers.errors.grpc.abort

::: archipy.helpers.errors.grpc.interceptors
