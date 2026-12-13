---
title: Temporal
description: API reference for the Temporal adapter ports, base, adapters, runtime, and worker.
---

# Temporal

The `temporal` adapter provides integration with Temporal, a durable workflow orchestration platform, including workflow
and activity definitions, worker management, and runtime configuration.

[Temporal tutorial](../../tutorials/adapters/temporal.md) · [`TemporalConfig`](../configs.md#archipy.configs.config_template.TemporalConfig)

## Ports

Abstract port interface defining the Temporal adapter contract.

::: archipy.adapters.temporal.ports

## Base

Base classes for Temporal workflow and activity implementations.

::: archipy.adapters.temporal.base

## Adapters

Concrete Temporal adapter implementing workflow and activity client operations.

::: archipy.adapters.temporal.adapters

## Runtime

Temporal runtime configuration and initialization utilities.

::: archipy.adapters.temporal.runtime

## Worker

Temporal worker setup for executing workflows and activities.

::: archipy.adapters.temporal.worker
