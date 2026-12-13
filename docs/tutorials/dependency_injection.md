---
title: Dependency Injection
description: Wire a repository into user lookup logic, override it for one scenario and expose the same logic through FastAPI.
---

# Dependency Injection

Build a user lookup with [dependency-injector](https://python-dependency-injector.ets-labs.org/).
First, run it against a small directory in memory. Then change the directory for one Behave scenario.
The optional FastAPI step exposes the same lookup over HTTP.

## Installation

In an empty Python 3.14+ project, install the container library through ArchiPy.

```bash
uv add "archipy[dependency-injection]"
mkdir -p configs logics repositories
```

## Why Dependency Injection?

`UserLogic` asks a repository for a user. The container selects the repository and supplies it to the constructor.
A CLI command, HTTP route and test can all use the same logic with different data sources.

## Basic Container Setup

### Project Layout

Save each block at the path on its first line. Run the commands from the directory containing `main.py`.

```text
your_app/
├── configs/
│   ├── app_config.py
│   └── containers.py
├── logics/user_logic.py
├── repositories/user_repository.py
└── main.py
```

### 1. Define Your Config

```python
# configs/app_config.py
from archipy.configs.base_config import BaseConfig


class AppConfig(BaseConfig):
    """Settings for the directory service."""

    APP_NAME: str = "directory"
```

### 2. Write the DI Container

First, create a repository with one operation. It reads from a dictionary, so this step needs no database.

```python
# repositories/user_repository.py
class UserRepository:
    """Read display names from a local directory."""

    def __init__(self, names: dict[str, str]) -> None:
        self._names = names

    def find_by_id(self, user_id: str) -> str | None:
        """Return the name or None for an unknown ID."""
        return self._names.get(user_id)
```

A `Singleton` provider reuses the same settings instance within the container.
A `Factory` provider builds an object on each call. Pass the repository provider to the logic factory
so it resolves the current repository each time.

```python
# configs/containers.py
from dependency_injector import containers, providers

from configs.app_config import AppConfig
from logics.user_logic import UserLogic
from repositories.user_repository import UserRepository


class ApplicationContainer(containers.DeclarativeContainer):
    """Construct the directory service and its dependencies."""

    config = providers.Singleton(AppConfig)
    user_repository = providers.Factory(UserRepository, names={"42": "Ada"})
    user_logic = providers.Factory(UserLogic, repository=user_repository)
```

### 3. Business Logic (Depends on Ports)

Any repository implementing `find_by_id` with this signature satisfies the protocol.

```python
# logics/user_logic.py
from typing import Protocol

from archipy.models.errors import NotFoundError


class UserRepositoryPort(Protocol):
    """Lookup needed by the service."""

    def find_by_id(self, user_id: str) -> str | None:
        """Return the name or None for an unknown ID."""
        ...


class UserLogic:
    """Look up a user through a repository port."""

    def __init__(self, repository: UserRepositoryPort) -> None:
        self._repo = repository

    def get_user(self, user_id: str) -> dict[str, str]:
        """Return a user or raise NotFoundError if the ID is unknown."""
        name = self._repo.find_by_id(user_id)
        if name is None:
            raise NotFoundError(resource_type="user")
        return {"id": user_id, "username": name}
```

### 4. Bootstrap in `main.py`

```python
# main.py
import logging

from archipy.configs.base_config import BaseConfig
from configs.containers import ApplicationContainer

logger = logging.getLogger(__name__)


def main() -> None:
    """Register settings before resolving application components."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    container = ApplicationContainer()
    BaseConfig.set_global(container.config())
    user = container.user_logic().get_user("42")
    logger.info("Found %s", user["username"])


if __name__ == "__main__":
    main()
```

Run `uv run python main.py`. Expect `Found Ada`. Change `"42"` to `"99"` in the call to
`get_user` to see [`NotFoundError`](../api_reference/models/errors.md#resource-errors).

### Use an adapter in a repository

For a Redis-backed directory, install `archipy[redis]` and configure a [development Redis server](adapters/redis.md).
Here is an alternative repository. The example uses the adapter’s default text decoding.

```python
# repositories/redis_user_repository.py
from archipy.adapters.redis.ports import RedisPort


class RedisUserRepository:
    """Read names stored under user:name:<id>."""

    def __init__(self, cache: RedisPort) -> None:
        self._cache = cache

    def find_by_id(self, user_id: str) -> str | None:
        """Return a stored name if present."""
        value = self._cache.get(f"user:name:{user_id}")
        return value.decode() if isinstance(value, bytes) else value
```

In `configs/containers.py`, import `RedisAdapter` from `archipy.adapters.redis.adapters` and
`RedisUserRepository` from `repositories.redis_user_repository`. Replace the `user_repository` definition
in the container with these providers.

```python
redis_adapter = providers.Singleton(RedisAdapter)
user_repository = providers.Factory(RedisUserRepository, cache=redis_adapter)
```

With this provider, `get_user("42")` reads `user:name:42`. Populate that key before the lookup.
Close the client with `container.redis_adapter().close()` on shutdown. The remaining examples use the
original in-memory directory.

## FastAPI Integration

Install `archipy[fastapi]` and create the `services` directory. Put `@inject` immediately above the
function. The synchronous route also works with a blocking repository.

```python
# services/user_service.py
from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends

from configs.containers import ApplicationContainer
from logics.user_logic import UserLogic

router = APIRouter(prefix="/users")


@router.get("/{user_id}")
@inject
def get_user(
    user_id: str,
    logic: UserLogic = Depends(Provide[ApplicationContainer.user_logic]),
) -> dict[str, str]:
    """Look up a user by ID."""
    return logic.get_user(user_id)
```

Wire the module that contains `Provide`. [`AppUtils.create_fastapi_app`](../api_reference/helpers/utils.md#app-utils)
registers the [exception handlers](../api_reference/helpers/errors.md#fastapi) that turn `NotFoundError` into HTTP 404.

```python
# app.py
from archipy.configs.base_config import BaseConfig
from archipy.helpers.utils.app_utils import AppUtils
from configs.containers import ApplicationContainer
from services import user_service

container = ApplicationContainer()
BaseConfig.set_global(container.config())
container.wire(modules=[user_service])

app = AppUtils.create_fastapi_app()
app.include_router(user_service.router)
```

Run `uv run uvicorn app:app`. Visit `/users/42` for `{"id":"42","username":"Ada"}` and `/users/99` for HTTP 404.

## Overriding Providers in Tests

Install `uv add --dev "archipy[behave]"` and create `features/steps`. A scoped override changes the
repository for new logic instances. The original provider returns when the block ends.

```gherkin
# features/directory.feature
Feature: Directory lookup

  Scenario: A temporary directory is isolated
    Given the application directory
    When I look up user "42" in a directory containing "Grace"
    Then the temporary lookup returns "Grace"
    And the application still returns "Ada" for user "42"
```

```python
# features/steps/directory_steps.py
from behave import given, then, when
from behave.runner import Context

from configs.containers import ApplicationContainer
from repositories.user_repository import UserRepository


@given("the application directory")
def create_directory(context: Context) -> None:
    """Create one container for this scenario."""
    context.container = ApplicationContainer()


@when('I look up user "{user_id}" in a directory containing "{name}"')
def lookup(context: Context, user_id: str, name: str) -> None:
    """Resolve the logic while the alternate directory is active."""
    with context.container.user_repository.override(UserRepository({user_id: name})):
        context.result = context.container.user_logic().get_user(user_id)


@then('the temporary lookup returns "{name}"')
def check_temporary(context: Context, name: str) -> None:
    """Check the value from the override."""
    assert context.result["username"] == name


@then('the application still returns "{name}" for user "{user_id}"')
def check_original(context: Context, name: str, user_id: str) -> None:
    """Check the original directory after leaving the context manager."""
    assert context.container.user_logic().get_user(user_id)["username"] == name
```

Run `uv run python -m behave features/directory.feature`. Expect one passing scenario.

## See Also

- [Configuration Management](config_management.md) for registering settings at startup
- [BDD Testing](testing_strategy.md) for integration tests with real services
- [PostgreSQL repository](adapters/postgres.md#repository-pattern) for database access behind a port
- [Error Handling](error_handling.md) for mapping domain exceptions to service responses
