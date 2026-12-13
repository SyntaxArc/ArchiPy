---
title: Configuration Management
description: Load a nested setting from the environment, register it at startup and check which values your app uses.
---

# Configuration Management

Give a service a name and a page limit, then change both without editing Python. You’ll see how the settings
reach FastAPI and SQLAlchemy before either connects to a service.

## Basic Configuration

Use a fresh directory with [uv and Python 3.14 or later](../getting-started/installation.md).
This example uses only the core package.

```bash
uv init --python 3.14 catalog
cd catalog
uv add archipy
```

### Defining a Configuration

Save this as `settings_demo.py`. The built-in sections already contain fields for the application name,
pagination and database connections. Add a field to the subclass only when your application needs a new setting.

```python
# settings_demo.py
import logging

from archipy.configs.base_config import BaseConfig

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)


class AppConfig(BaseConfig):
    """Settings for the catalog service."""

    APP_NAME: str = "catalog"
    API_PREFIX: str = "/v1"


config = AppConfig()
BaseConfig.set_global(config)
current = BaseConfig.global_config()
logger.info("Service %s at %s", current.FASTAPI.PROJECT_NAME, config.API_PREFIX)
logger.info("Page limit %s", current.PAGINATION.MAX_ITEMS)
logger.info("Count threshold %s", current.POSTGRES_SQLALCHEMY.COUNT_THRESHOLD)
```

### Using the Configuration

Run the file from the project directory.

```bash
uv run python settings_demo.py
```

With the defaults, you should see these three lines.

```text
Service catalog at /v1
Page limit 10000
Count threshold 10000
```

Call [`BaseConfig.set_global()`](../api_reference/configs.md#archipy.configs.base_config.BaseConfig.set_global)
once at startup, before constructing adapters. It calls `customize()` and stores the instance.
`global_config()` raises `AssertionError` if you read it before this step.

## Environment Variables

Run the same file with two overrides. In a POSIX shell these values apply to this command only.

```bash
APP_NAME=inventory PAGINATION__MAX_ITEMS=500 uv run python settings_demo.py
```

```text
Service inventory at /v1
Page limit 500
Count threshold 500
```

The double underscore in `PAGINATION__MAX_ITEMS` selects `config.PAGINATION.MAX_ITEMS`.
ArchiPy uses this limit as the default [SQLAlchemy count threshold](adapters/sqlalchemy.md#count-threshold).
Try adding `POSTGRES_SQLALCHEMY__COUNT_THRESHOLD=200` to the same command. Only the last line changes.

## Environment-Specific Configurations

For local development, put these settings in a file named `.env` in the working directory.
Exclude this file from version control. Run `uv run python settings_demo.py` again to see the new service name
and URL prefix.

```bash
APP_NAME=catalog-dev
API_PREFIX=/v2
ENVIRONMENT=DEV
```

`ENVIRONMENT` accepts [`EnvironmentType` values](../api_reference/configs.md#environment-type) such as
`LOCAL`, `DEV`, `TEST` and `PRODUCTION`. Use the same class in each deployment. To change one value
temporarily, supply it in the process environment. Check the [priority order](#priority-order) if an override
appears to have no effect.

## Nested Configurations

For application-specific settings, define a nested Pydantic model. Add the following class above `AppConfig`.

```python
from pydantic import BaseModel, ConfigDict, Field


class CatalogSettings(BaseModel):
    """Limits for the catalog endpoint."""

    model_config = ConfigDict(extra="forbid")
    PAGE_SIZE: int = Field(default=20, ge=1, le=100)
```

Add `CATALOG: CatalogSettings = CatalogSettings()` inside `AppConfig`. Set `CATALOG__PAGE_SIZE=25`
and read `config.CATALOG.PAGE_SIZE`. A value of `0` fails validation when you construct `AppConfig`.

## Configuration Template

`BaseConfig` already includes the [service templates](../api_reference/configs.md#config-templates).
Use their exact field names. For example, `REDIS__MASTER_HOST` sets `config.REDIS.MASTER_HOST`.
A new field named `REDIS_HOST` would be independent of the adapter.

When `APP_NAME` is set, `customize()` fills unset or placeholder values for `OTEL.SERVICE_NAME`,
`FASTAPI.PROJECT_NAME`, `AUTH.JWT.ISSUER` and `TEMPORAL.CLIENT_IDENTITY`. Keep explicit service overrides
by calling `super().customize()` when extending the hook.

## Configuration in Different Components

The following snippets assume you have called `BaseConfig.set_global(config)` in the same process.

### With FastAPI

Install `archipy[fastapi]`. This endpoint returns the service name and environment only.

```python
from archipy.configs.base_config import BaseConfig
from archipy.helpers.utils.app_utils import AppUtils

app = AppUtils.create_fastapi_app()


@app.get("/info")
def get_service_info() -> dict[str, str]:
    """Return public service metadata."""
    current = BaseConfig.global_config()
    return {"name": current.FASTAPI.PROJECT_NAME, "environment": current.ENVIRONMENT.value}
```

### With gRPC TLS

Install `archipy[grpc]`. Servers and client channels stay plaintext unless TLS is enabled in the `GRPC` section. Keep certificate and key
files outside version control and load their paths from the environment.

| Setting                                                      | Purpose                                                         |
|--------------------------------------------------------------|-----------------------------------------------------------------|
| `GRPC__TLS__IS_ENABLED`                                          | Bind the server port with TLS                                   |
| `GRPC__TLS__CERT_FILE`, `GRPC__TLS__KEY_FILE`                  | PEM server certificate chain and private key (both required)    |
| `GRPC__TLS__CA_FILE`                                          | PEM CA bundle that verifies client certificates                 |
| `GRPC__TLS__REQUIRE_CLIENT_AUTH`                              | Reject clients without a valid certificate (needs the CA file)  |
| `GRPC__STUB_TLS__IS_ENABLED`                                     | Open client channels with TLS                                   |
| `GRPC__STUB_TLS__CA_FILE`                                     | PEM CA bundle that verifies the server (default: gRPC roots)    |
| `GRPC__STUB_TLS__CERT_FILE`, `GRPC__STUB_TLS__KEY_FILE`        | Client certificate and key for mutual TLS (set together)        |

```python
from archipy.configs.base_config import BaseConfig
from archipy.helpers.utils.app_utils import AppUtils

config = BaseConfig.global_config()

# Server: add_grpc_port uses add_secure_port when GRPC.TLS.IS_ENABLED, add_insecure_port otherwise
server = AppUtils.create_grpc_app(config)
AppUtils.add_grpc_port(server, config)  # binds GRPC.SERVE_HOST:GRPC.SERVE_PORT
server.start()

# Client: create_grpc_channel uses ssl_channel_credentials when GRPC.STUB_TLS.IS_ENABLED
channel = AppUtils.create_grpc_channel(config, "service.internal:8100")  # aio=True for grpc.aio
```

### With gRPC options, compression and shutdown grace

`GRPC.SERVER_OPTIONS_CONFIG_LIST` and `GRPC.STUB_OPTIONS_CONFIG_LIST` accept integer and string values. The server
list goes to `create_grpc_app` / `create_async_grpc_app`; the stub list goes to `create_grpc_channel`.

| Setting                         | Purpose                                                                              |
|---------------------------------|--------------------------------------------------------------------------------------|
| `GRPC__SERVER_COMPRESSION`      | `none`, `deflate` or `gzip`; used when `compression` is not passed (default: gRPC)   |
| `GRPC__STUB_COMPRESSION`        | `none`, `deflate` or `gzip` for channels from `create_grpc_channel` (default: gRPC)  |
| `GRPC__SHUTDOWN_GRACE_SECONDS`  | Drain time for `AppUtils.stop_grpc_app` (default: abort in-flight RPCs at once)      |

```python
AppUtils.stop_grpc_app(server, config)  # server.stop(GRPC.SHUTDOWN_GRACE_SECONDS); await it for an async server
```

### With Database Adapters

Install `archipy[postgres,sqlalchemy]` and supply the [PostgreSQL connection settings](adapters/postgres.md#configuration).

```python
from archipy.adapters.postgres.sqlalchemy.adapters import PostgresSQLAlchemyAdapter
from archipy.configs.base_config import BaseConfig

config = BaseConfig.global_config()

# Create PostgreSQL adapter with global config (reads from config.POSTGRES_SQLALCHEMY)
adapter = PostgresSQLAlchemyAdapter()
```

### With Redis Adapters

Install `archipy[redis]` and set the [Redis host and port](adapters/redis.md#configuration).

```python
from archipy.adapters.redis.adapters import RedisAdapter

# Create Redis adapter using global config (reads from config.REDIS automatically)
redis_adapter = RedisAdapter()
```

## Vault-backed Secrets

When the optional `vault` extra is installed, `BaseConfig` can load KV v2 secrets from
HashiCorp Vault at startup via `VaultSettingsSource`.

### Installation

```bash
uv add "archipy[vault]"
```

### Enabling the settings source

Export the bootstrap settings **before** constructing `BaseConfig`. The Vault source reads the process
environment directly. Putting these values only in `.env` will not activate it. Replace the server, token
file and KV v2 path with values from your deployment.

```bash
export VAULT__ENABLED=true
export VAULT__ADDR=https://vault.example.com:8200
export VAULT__AUTH_METHOD=token
export VAULT__TOKEN_FILE=/run/secrets/vault-token
export VAULT__MOUNT_POINT=secret
export VAULT__SECRET_PATHS='["myapp/config"]'
```

A secret at `myapp/config` can contain keys such as `REDIS__PASSWORD` or `POSTGRES_SQLALCHEMY__PASSWORD`.
For runtime reads, writes, dynamic leases and transit encryption, see the [Vault adapter](adapters/vault.md).

### Priority order

When two sources supply the same setting, the first source in this list wins.

1. Secret files from a configured secrets directory
2. Vault KV v2 when `VAULT__ENABLED=true`
3. The `[tool.configs]` table in `pyproject.toml`
4. The TOML file selected by `model_config`, if configured
5. Process environment variables
6. The `.env` file
7. Constructor arguments
8. Field defaults

To read `configs.toml`, set `model_config = SettingsConfigDict(toml_file="configs.toml")` on your
`BaseConfig` subclass. Import `SettingsConfigDict` from `pydantic_settings`.
To change the order, override [`settings_customise_sources`](../api_reference/configs.md#archipy.configs.base_config.BaseConfig.settings_customise_sources).

## Secret Fields

`REDIS.PASSWORD` is an optional `SecretStr`. The Redis adapter handles it directly. If a separate SDK
requires a plain string, unwrap it only at the call site and handle the unset case.

```python
password = config.REDIS.PASSWORD
sdk_password = password.get_secret_value() if password is not None else None
```

## Best Practices

- Log individual non-sensitive fields. A full config dump or database URL can contain credentials.
- Use the exact uppercase field names. Empty environment values are ignored.
- Register settings before importing application modules that create adapters at module scope.

## See Also

- [API Reference - Configs](../api_reference/configs.md) - Full configuration API documentation
- [Vault Adapter Tutorial](adapters/vault.md) - Runtime Vault operations
- [Tutorials Overview](index.md) - Overview of all tutorials
