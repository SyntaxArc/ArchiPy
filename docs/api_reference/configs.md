---
title: Configs
description: API reference for ArchiPy configuration classes and settings.
---

# Configs

Use [`BaseConfig`](#base-config) to load settings and [configuration templates](#config-templates) to configure
one component directly. The [configuration tutorial](../tutorials/config_management.md) includes a runnable
example and the [source priority order](../tutorials/config_management.md#priority-order).

## Overview

| Settings | Fields on `BaseConfig` |
|---|---|
| [Databases](#database-configs) | `SQLALCHEMY`, `POSTGRES_SQLALCHEMY`, `MYSQL_SQLALCHEMY`, `SQLITE_SQLALCHEMY`, `STARROCKS_SQLALCHEMY`, `SCYLLADB` |
| [Search](#search-analytics-configs) | `ELASTIC` |
| [Services](#service-configs) | `REDIS`, `KAFKA`, `EMAIL`, `MINIO`, `KEYCLOAK`, `PYDANTIC_AI`, `VAULT`, `TEMPORAL` |
| [Web and RPC](#web-framework-configs) | `FASTAPI`, `UVICORN`, `GRPC_RATE_LIMIT`, `GRPC` |
| [Observability](#observability-configs) | `OTEL` |
| [Payments](#payment-configs) | `PARSIAN_SHAPARAK`, `SAMAN_SHAPARAK` |
| [Application](#application-configs) | `AUTH`, `FILE`, `DATETIME`, `PAGINATION` |
| [Environment](#environment-type) | `ENVIRONMENT` |

## Quick Start

`set_global()` calls `customize()` before registering the instance. Calling `global_config()` before
registration raises `AssertionError`.

```python
from archipy.configs.base_config import BaseConfig

config = BaseConfig(APP_NAME="catalog")
BaseConfig.set_global(config)
current = BaseConfig.global_config()
```

## Nested Settings

Use the exact field names and join nested keys with `__` in the environment. Empty values are ignored.
For example, the following settings configure `REDIS.TLS` and two other nested groups.

```bash
REDIS__TLS__IS_ENABLED=true
REDIS__TLS__CA_CERTS=/certs/ca.pem
VAULT__APPROLE__ROLE_ID=my-role
AUTH__JWT__ISSUER=my-service
```

The equivalent Redis template accepts a dictionary for the `TLS` group.

```python
from archipy.configs.config_template import RedisConfig

RedisConfig(TLS={"IS_ENABLED": True, "CA_CERTS": "/certs/ca.pem"})
```

See the [6.0 upgrade guide](../community/deprecations.md#configuration) for the former flat field names.

## API Stability

`BaseConfig`, the configuration templates and `EnvironmentType` are stable APIs.

## Core Classes

### BaseConfig {#base-config}

`APP_NAME` supplies defaults for `OTEL.SERVICE_NAME`, `FASTAPI.PROJECT_NAME`, `AUTH.JWT.ISSUER`
and `TEMPORAL.CLIENT_IDENTITY`. An explicit service identity takes precedence.

::: archipy.configs.base_config
    options:
      heading_level: 4
      members: [BaseConfig]

## Config Templates {#config-templates}

Import these classes from `archipy.configs.config_template`. Each template validates the fields for one section.

### Database Configs

::: archipy.configs.config_template.SQLAlchemyConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.PostgresSQLAlchemyConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.MySQLSQLAlchemyConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.SQLiteSQLAlchemyConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.StarRocksSQLAlchemyConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.ScyllaDBConfig
    options:
      heading_level: 4

### Search & Analytics Configs

::: archipy.configs.config_template.ElasticsearchConfig
    options:
      heading_level: 4

### Service Configs

::: archipy.configs.config_template.RedisConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.RedisMode
    options:
      heading_level: 4

::: archipy.configs.config_template.KafkaConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.EmailConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.MinioConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.KeycloakConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.PydanticAIConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.VaultConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.TemporalConfig
    options:
      heading_level: 4

### Web Framework Configs

Set `FASTAPI__MAX_BODY_SIZE` to cap the total request in bytes, including files and multipart overhead.
Set `FASTAPI__FORM_LIMITS__MAX_FIELDS`, `FASTAPI__FORM_LIMITS__MAX_FILES`, and
`FASTAPI__FORM_LIMITS__MAX_PART_SIZE` (or `FASTAPI__FORM_LIMITS` to a JSON object with the same keys).
`MAX_PART_SIZE` limits individual text fields. FastAPI supplies its defaults for omitted settings.
FastAPI returns HTTP 413 for an oversized body and HTTP 400 for a form parsing limit.

```bash
FASTAPI__MAX_BODY_SIZE=10485760
FASTAPI__FORM_LIMITS__MAX_FIELDS=20
FASTAPI__FORM_LIMITS__MAX_FILES=4
FASTAPI__FORM_LIMITS__MAX_PART_SIZE=65536
```

::: archipy.configs.config_template.FastAPIConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.UvicornConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.GrpcRateLimitConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.GrpcConfig
    options:
      heading_level: 4

### Observability Configs

::: archipy.configs.config_template.OpentelemetryConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.OtelLogsExporter
    options:
      heading_level: 4

::: archipy.configs.config_template.OtelMetricsExporter
    options:
      heading_level: 4

::: archipy.configs.config_template.OtelSampler
    options:
      heading_level: 4

### Payment Configs

::: archipy.configs.config_template.ParsianShaparakConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.SamanShaparakConfig
    options:
      heading_level: 4

### Application Configs

::: archipy.configs.config_template.AuthConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.FileConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.DatetimeConfig
    options:
      heading_level: 4

::: archipy.configs.config_template.PaginationConfig
    options:
      heading_level: 4

## Environment Type

::: archipy.configs.environment_type

## Source Code

[Browse the configuration package](https://github.com/SyntaxArc/ArchiPy/tree/master/archipy/configs)
