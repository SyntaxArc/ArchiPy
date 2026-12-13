---
title: Quickstart
description: Get an ArchiPy application running in under five minutes with a config, a Redis adapter, and a TTL cache backed by Redis.
---

# Quickstart

This guide walks you through creating a minimal ArchiPy application from scratch. You will have a running service
with a typed config, a Redis adapter, and a TTL cache backed by Redis in under five minutes.

## Prerequisites

- Python 3.14 or later
- `uv` package manager ([installation guide](https://docs.astral.sh/uv/getting-started/installation/))
- A running Redis instance. The example uses `localhost:6379` by default.

> **Tip:** Check your Python version:
>
> ```bash
> python --version  # must be 3.14+
> ```

For a disposable local Redis instance, run this in another terminal. Press Ctrl+C there to stop it.

```bash
docker run --rm -p 127.0.0.1:6379:6379 redis:8-alpine
```

## Step 1 — Create the Project

```bash
mkdir my_service && cd my_service
uv init --python 3.14
mkdir -p configs adapters logics
```

## Step 2 — Install ArchiPy

```bash
uv add "archipy[redis]" click
```

## Step 3 — Define the Configuration

Create a configuration class that extends `BaseConfig`. Override `customize()` to apply service-specific defaults after
all sources are loaded:

```python
# configs/app_config.py
import logging

from archipy.configs.base_config import BaseConfig
from archipy.configs.environment_type import EnvironmentType

logger = logging.getLogger(__name__)


class AppConfig(BaseConfig):
    """Service-level configuration.

    All ArchiPy config sections (REDIS, FASTAPI, etc.) are inherited.
    Set APP_NAME so customize() fills OTEL, FastAPI title, JWT issuer, and Temporal identity.
    Override `customize` for other service-specific defaults.
    """

    APP_NAME: str = "my-service"

    def customize(self) -> None:
        """Apply service-specific configuration overrides."""
        super().customize()
        self.UVICORN.RELOAD = self.ENVIRONMENT == EnvironmentType.LOCAL


config = AppConfig()
BaseConfig.set_global(config)
logger.info("Config loaded for %s (env=%s)", config.APP_NAME, config.ENVIRONMENT)
```

## Step 4 — Connect to Redis

Create a Redis adapter using the global config. Set `REDIS__MASTER_HOST` and `REDIS__PORT` if Redis is running elsewhere.

```python
# adapters/cache_adapter.py
import logging
from archipy.adapters.redis.adapters import RedisAdapter

logger = logging.getLogger(__name__)

redis = RedisAdapter()  # reads config.REDIS automatically
logger.info("Redis adapter ready")
```

## Step 5 — Add a Caching Layer with Redis

Use `RedisAdapter` to cache function results in Redis with a TTL:

```python
# logics/user_logic.py
import logging

from adapters.cache_adapter import redis

logger = logging.getLogger(__name__)

_CACHE_TTL = 60  # seconds


def get_user_name(user_id: str) -> str:
    """Fetch a user name, served from Redis cache when available.

    Args:
        user_id: Unique user identifier.

    Returns:
        The user's display name.
    """
    cache_key = f"user:name:{user_id}"
    cached = redis.get(cache_key)
    if cached is not None:
        return str(cached)

    logger.info("Cache miss — fetching user %s from database", user_id)
    name = f"User-{user_id}"  # replace with a real DB call
    redis.set(cache_key, name, ex=_CACHE_TTL)
    return name
```

## Step 6 — Run the App

```python
# manage.py
import logging

import click

import configs.app_config  # noqa: F401 — triggers BaseConfig.set_global
from logics.user_logic import get_user_name

logging.basicConfig(level="INFO")
logger = logging.getLogger(__name__)


@click.group()
def cli():
    """Management commands for my_service."""


@cli.command()
@click.argument("user_id", default="42")
def run(user_id: str) -> None:
    """Run a quick cache demonstration."""
    logger.info("%s", get_user_name(user_id))
    logger.info("%s", get_user_name(user_id))  # returns from cache


if __name__ == "__main__":
    cli()
```

```bash
uv run python manage.py run
```

You should see:

```text
INFO:logics.user_logic:Cache miss — fetching user 42 from database
INFO:__main__:User-42
INFO:__main__:User-42
```

The first call caches the result for 60 seconds. The second call reads it from Redis. If you rerun the example
within that window, both calls can hit the cache. Pass a different user ID to see a fresh miss.

---

## What's Next

Now that the basics work, explore the full feature set:

- [Concepts](concepts.md) — understand the four-layer architecture and import rules
- [Project Structure](project_structure.md) — recommended folder layout for a full service
- [Configuration Management](../tutorials/config_management.md) — environment variables, `.env` files, nested config
- [Dependency Injection](../tutorials/dependency_injection.md) — wire adapters and logic with a DI container
- [Tutorials](../tutorials/index.md) — guides for every adapter (PostgreSQL, Kafka, Keycloak, …)
