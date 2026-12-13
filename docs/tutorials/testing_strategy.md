---
title: BDD Testing
description: BDD testing patterns for ArchiPy applications — Gherkin features, mock adapters, testcontainers, and the Ports & Adapters pattern.
---

# BDD Testing

ArchiPy's layered architecture makes testing straightforward. Each layer can be tested in isolation, and the
Ports & Adapters pattern ensures business logic never depends on real infrastructure.

## Overview

ArchiPy uses **BDD (Behave)** as its sole test framework. All scenarios — including those that use mock
adapters and in-memory fakes — are written as Gherkin features with Behave step definitions.

| Level               | Tool                        | Scope                             | Speed | Requires infrastructure |
|---------------------|-----------------------------|-----------------------------------|-------|-------------------------|
| BDD (integration)   | `behave` + `testcontainers` | Adapter against real service      | Slow  | Yes (Docker)            |
| BDD (mock adapters) | `behave` + mocks            | Single adapter / helper behaviour | Fast  | No                      |

> **Preferred approach:** test against real services started by `testcontainers`. Mocks are a secondary option for
> logic that never touches the service's real behaviour — see
> [When a Mock Is Acceptable](#testing-with-mock-adapters-when-a-mock-is-acceptable).

> **Tip:** Features that require a running service are tagged with `@needs-*`. Skip infrastructure-heavy scenarios when
> Docker is not available:

```bash
uv run behave --tags=~@needs-redis         # skip Redis scenarios
uv run behave --tags=@needs-postgres       # run only Postgres scenarios
uv run behave --tags="not (@needs-redis or @needs-postgres or @needs-kafka)"
```

---

## Integration Testing with `testcontainers`

Integration scenarios verify that adapters work correctly against real services. ArchiPy manages all
Docker containers through a centralised `ContainerManager` and a tag-driven startup mechanism — you never
start containers manually inside step definitions.

### Installation

```bash
uv add --dev "archipy[behave,redis,testcontainers]"
```

The example uses the Redis adapter. Docker must be running. `ContainerManager` and
`ScenarioContextPoolManager` are [repository fixtures](https://github.com/SyntaxArc/ArchiPy/tree/master/features).
The extra installs the Testcontainers libraries. In your own project, supply the Behave hooks and fixtures.

### How it works

```text
features/
├── environment.py                  # Behave hooks: TestConfig, ContainerManager, ScenarioContextPoolManager
├── test_containers.py              # ContainerManager + per-service container classes (Singleton)
├── scenario_context.py             # Per-scenario isolated storage + cleanup
├── scenario_context_pool_manager.py # Singleton pool of ScenarioContext objects, keyed by scenario ID
└── steps/
    └── *.py                        # Step definitions — access containers via context.scenario_context_pool
```

The lifecycle is:

1. `before_all` — initialises `TestConfig` (reads `.env.test`), sets global config, wires `ContainerManager` and
   `ScenarioContextPoolManager` onto `context`.
2. `before_feature` — reads `@needs-*` tags; calls `ContainerManager.start_containers()` for only the services required
   by that feature.
3. `before_scenario` — allocates an isolated `ScenarioContext` from the pool for the current scenario.
4. `after_scenario` — cleans up the `ScenarioContext` (closes DB sessions, disposes engines, resets
   `SessionManagerRegistry`).
5. `after_feature` / `after_all` — stops all started containers.

### `environment.py`

```python
# features/environment.py
import logging
import uuid

from behave.model import Feature, Scenario
from behave.runner import Context
from features.scenario_context_pool_manager import ScenarioContextPoolManager
from features.test_containers import ContainerManager
from pydantic_settings import SettingsConfigDict

from archipy.adapters.base.sqlalchemy.session_manager_registry import SessionManagerRegistry
from archipy.configs.base_config import BaseConfig


class TestConfig(BaseConfig):
    """Extends BaseConfig with Docker image references read from .env.test."""

    model_config = SettingsConfigDict(env_file=".env.test")

    REDIS__IMAGE: str
    POSTGRES__IMAGE: str
    KAFKA__IMAGE: str
    # ... add images for every service you test


config = TestConfig()
BaseConfig.set_global(config)


def before_all(context: Context) -> None:
    logging.basicConfig(level=logging.INFO)
    context.logger = logging.getLogger("behave.tests")
    context.scenario_context_pool = ScenarioContextPoolManager()
    context.test_containers = ContainerManager


def before_feature(context: Context, feature: Feature) -> None:
    """Start only the containers needed by this feature's @needs-* tags."""
    if hasattr(feature, "tags") and feature.tags:
        feature_tags = [str(tag) for tag in feature.tags]
        required = ContainerManager.extract_containers_from_tags(feature_tags)
        if required:
            ContainerManager.start_containers(list(required))


def before_scenario(context: Context, scenario: Scenario) -> None:
    if not hasattr(scenario, "id"):
        scenario.id = str(uuid.uuid4())
    scenario_context = context.scenario_context_pool.get_context(scenario.id)
    scenario_context.store("test_containers", context.test_containers)


def after_scenario(context: Context, scenario: Scenario) -> None:
    scenario_id = getattr(scenario, "id", "unknown")
    if hasattr(context, "scenario_context_pool"):
        context.scenario_context_pool.cleanup_context(scenario_id)
    SessionManagerRegistry.reset()


def after_feature(context: Context, feature: Feature) -> None:
    if hasattr(context, "test_containers"):
        context.test_containers.stop_all()


def after_all(context: Context) -> None:
    if hasattr(context, "test_containers"):
        context.test_containers.stop_all()
    if hasattr(context, "scenario_context_pool"):
        context.scenario_context_pool.cleanup_all()
```

### Tagging features for container startup

Tag a feature file with `@needs-<service>` to have `ContainerManager` start the required container
before any scenario in that feature runs:

```gherkin
# features/redis_cache.feature
@needs-redis
Feature: Redis cache adapter

  Scenario: Store and retrieve a value
    Given the Redis adapter is initialised
    When I store "hello" under key "greeting"
    Then retrieving "greeting" returns "hello"
```

Available tags: `@needs-redis`, `@needs-postgres`, `@needs-mysql`, `@needs-kafka`, `@needs-keycloak`,
`@needs-minio`, `@needs-elasticsearch`, `@needs-scylladb`, `@needs-starrocks`, `@needs-temporal`.

### Using `ScenarioContext` in step definitions

`ScenarioContext` provides per-scenario isolated storage. Access it from the pool by scenario ID:

```python
# features/steps/redis_adapter_steps.py
import logging
from behave import given, then, when
from features.test_containers import ContainerManager
from archipy.adapters.redis.adapters import RedisAdapter

logger = logging.getLogger(__name__)


@given("the Redis adapter is initialised")
def step_redis_init(context):
    # ContainerManager already started the container via @needs-redis tag.
    # Global config was patched automatically when the container started.
    scenario_ctx = context.scenario_context_pool.get_context(context.scenario.id)
    scenario_ctx.adapter = RedisAdapter()   # uses patched global config


@when('I store "{value}" under key "{key}"')
def step_store(context, value, key):
    scenario_ctx = context.scenario_context_pool.get_context(context.scenario.id)
    scenario_ctx.adapter.set(key, value)


@then('retrieving "{key}" returns "{expected}"')
def step_retrieve(context, key, expected):
    scenario_ctx = context.scenario_context_pool.get_context(context.scenario.id)
    result = scenario_ctx.adapter.get(key)
    assert result == expected
    logger.info("Redis value for key '%s' matched expected '%s'", key, expected)
```

> **Tip:** Each `*TestContainer.start()` updates `BaseConfig.global_config()` with the live container host and port.
> Adapters constructed after container startup automatically connect to the right endpoint — no manual config wiring
> needed in step definitions.

> **Warning:** Each container start adds several seconds. Containers are started per-feature and stopped after
> each feature — `ContainerManager` skips already-running containers so sharing across features
> within a run is handled automatically.

### Skipping infrastructure-heavy scenarios

```bash
uv run behave --tags=~@needs-redis          # skip Redis scenarios
uv run behave --tags=@needs-postgres        # run only Postgres scenarios
uv run behave --tags="not (@needs-redis or @needs-kafka)"  # skip either service
```

---

## Testing with Mock Adapters (When a Mock Is Acceptable)

Prefer the real `testcontainers` flow above. Reach for a mock only when the scenario exercises your own logic and does
not depend on the service's real semantics (Lua scripts, pipelines, newer commands such as `INCREX`, SQL behaviour,
transactions). Mocks can silently diverge from the real service, so keep at least one container-backed scenario for
every adapter you rely on.

### The Mock Adapter Pattern

Every ArchiPy adapter provides a `ports.py` abstract interface. Your business logic depends only on the
abstract port — not on the concrete adapter. This means you can swap the real adapter for an in-memory mock
in Behave step definitions:

```text
Production:  YourLogic → RedisAdapter (real Redis)
Test:        YourLogic → RedisMock (in-memory dict)
```

### Using the Built-in `RedisMock`

`RedisMock` uses `fakeredis`. Install `uv add --dev "archipy[behave,redis,fakeredis]"` for this
logic-only example. The two session examples below are alternatives. Choose one set of steps to avoid
registering the same `Given` twice.

```python
# features/steps/session_steps.py
import logging
from behave import given, then, when
from archipy.adapters.redis.mocks import RedisMock
from archipy.configs.config_template import RedisConfig

logger = logging.getLogger(__name__)


@given("an empty session cache")
def step_empty_cache(context) -> None:
    context.cache = RedisMock(redis_config=RedisConfig())


@when('a session "{session_id}" is stored with value "{value}"')
def step_store_session(context, session_id: str, value: str) -> None:
    context.cache.set(f"session:{session_id}", value, ex=300)


@then('retrieving session "{session_id}" returns "{expected}"')
def step_get_session(context, session_id: str, expected: str) -> None:
    result = context.cache.get(f"session:{session_id}")
    assert result == expected
    logger.info("Session %s retrieved correctly", session_id)
```

### Using the Redis client directly { #using-fakeredis-for-a-more-complete-redis-mock }

For a Redis client without the ArchiPy adapter, use `fakeredis` directly. Run pipeline and Lua checks against a real server.

```bash
uv add --dev "archipy[behave,fakeredis]"
```

```python
# features/steps/counter_steps.py
import logging
import fakeredis
from behave import given, then, when

logger = logging.getLogger(__name__)


def make_fake_redis() -> fakeredis.FakeRedis:
    """Create a client for a scenario that uses redis-py directly."""
    return fakeredis.FakeRedis(decode_responses=True)


@given("a fresh Redis counter at zero")
def step_fresh_counter(context) -> None:
    context.client = make_fake_redis()
    context.client.set("counter", "0")


@when("the counter is incremented")
def step_increment_counter(context) -> None:
    context.client.incr("counter")


@then("the counter value is 1")
def step_assert_counter(context) -> None:
    assert context.client.get("counter") == "1"
    logger.info("Counter increment scenario passed")
```

### Writing a Custom Mock for Other Adapters

For a logic-only scenario, define a small application port and supply a deterministic implementation.
The example below answers a single question about a user. Use a real database for constraints, sessions
and transactions.

```python
from typing import Protocol


class UserDirectory(Protocol):
    """Lookup required by the greeting service."""

    def name_for(self, user_id: str) -> str | None:
        """Return the display name for a known user."""
        ...


class ExampleDirectory:
    """Fixed names for a single scenario."""

    def name_for(self, user_id: str) -> str | None:
        """Return a known name or simulate a missing user."""
        return {"42": "Ada"}.get(user_id)


directory: UserDirectory = ExampleDirectory()
assert directory.name_for("42") == "Ada"
assert directory.name_for("99") is None
```

For SQLAlchemy integration scenarios, use a real adapter implementing
[`SQLAlchemyPort` or `AsyncSQLAlchemyPort`](../api_reference/adapters/base.md#ports).

---

## Testing with Ports & Adapters

The session service needs only the Redis port. A missing session raises `NotFoundError`.

### Structure: Logic Layer Depends on Ports

```python
# session_service.py
import logging
from archipy.adapters.redis.ports import RedisPort
from archipy.models.errors import NotFoundError

logger = logging.getLogger(__name__)


class UserSessionService:
    """Manages user sessions backed by a cache.

    Args:
        cache: A Redis-compatible cache adapter (real or mock).
    """

    def __init__(self, cache: RedisPort) -> None:
        self._cache = cache

    def get_session(self, session_id: str) -> str:
        """Retrieve a user session by ID.

        Args:
            session_id: The session identifier.

        Returns:
            The session data string.

        Raises:
            NotFoundError: If the session does not exist.
        """
        value = self._cache.get(f"session:{session_id}")
        if value is None:
            raise NotFoundError(resource_type="session", additional_data={"session_id": session_id})
        logger.debug("Session retrieved")
        return value.decode() if isinstance(value, bytes) else value
```

### BDD Scenario: Inject the Mock (or a Real Container)

```gherkin
# features/user_session.feature
Feature: User session management

  Scenario: Retrieve an existing session
    Given an empty session cache
    And session "xyz" is stored with value "user_id:7"
    When I retrieve session "xyz"
    Then the result is "user_id:7"

  Scenario: Session not found raises an error
    Given an empty session cache
    When I retrieve session "nonexistent"
    Then a NotFoundError is raised
```

```python
# features/steps/session_service_steps.py
import logging
from behave import given, then, when
from archipy.adapters.redis.mocks import RedisMock
from archipy.configs.config_template import RedisConfig
from archipy.models.errors import NotFoundError
from session_service import UserSessionService

logger = logging.getLogger(__name__)


@given("an empty session cache")
def step_empty_cache(context) -> None:
    context.cache = RedisMock(redis_config=RedisConfig())
    context.service = UserSessionService(cache=context.cache)
    context.error = None
    context.result = None


@given('session "{session_id}" is stored with value "{value}"')
def step_store_session(context, session_id: str, value: str) -> None:
    context.cache.set(f"session:{session_id}", value)


@when('I retrieve session "{session_id}"')
def step_retrieve_session(context, session_id: str) -> None:
    try:
        context.result = context.service.get_session(session_id)
    except NotFoundError as e:
        context.error = e


@then('the result is "{expected}"')
def step_assert_result(context, expected: str) -> None:
    assert context.result == expected
    logger.info("Session retrieved correctly")


@then("a NotFoundError is raised")
def step_assert_not_found(context) -> None:
    assert isinstance(context.error, NotFoundError)
    logger.info("NotFoundError raised as expected")
```

### Feature Directory Layout

```text
your_app/
├── logics/
│   └── user_session_service.py
└── features/
    ├── environment.py                    # TestConfig, ContainerManager, ScenarioContextPoolManager hooks
    ├── test_containers.py                # ContainerManager + per-service Singleton container classes
    ├── scenario_context.py               # Per-scenario isolated storage + cleanup
    ├── scenario_context_pool_manager.py  # Singleton pool of ScenarioContext, keyed by scenario ID
    ├── user_session.feature              # @needs-redis — uses RedisMock (no Docker; secondary)
    ├── redis_integration.feature         # @needs-redis — uses real container (preferred)
    └── steps/
        ├── session_service_steps.py
        └── redis_adapter_steps.py
```

---

## Advanced Gherkin Patterns

### Data Tables

Run this scenario against the [complete user service](../getting-started/complete_user_example.md#local-setup).
Use a disposable database, run `init-db` first and keep Redis running. From the project root, run
`uv add --dev behave` and `export PYTHONPATH=.:my_app`. The unique suffix lets you rerun the scenario.

```gherkin
# features/user_management.feature
Feature: User Management

  Scenario: Create multiple users
    When I register the following users
      | username | email             |
      | john     | john@example.org  |
      | alice    | alice@example.org |
      | bob      | bob@example.org   |
    Then all users should be saved in the database
```

```python
# features/steps/user_steps.py
import logging
from uuid import uuid4

from behave import then, when
from fastapi.testclient import TestClient
from sqlalchemy import select

from archipy.adapters.base.sqlalchemy.atomic import postgres_sqlalchemy_atomic
from archipy.adapters.postgres.sqlalchemy.adapters import PostgresSQLAlchemyAdapter
from manage import create_app
from models.entities.user import User

logger = logging.getLogger(__name__)


@when("I register the following users")
def step_create_many(context):
    """Submit each row through the registration endpoint."""
    suffix = uuid4().hex
    context.expected_users = {}
    with TestClient(create_app()) as client:
        for row in context.table:
            username = f"{row['username']}-{suffix}"
            local, domain = row["email"].split("@")
            email = f"{local}+{suffix}@{domain}"
            response = client.post("/api/v1/users/", json={"username": username, "email": email})
            assert response.status_code == 201, response.text
            context.expected_users[username] = email


@then("all users should be saved in the database")
@postgres_sqlalchemy_atomic
def step_all_saved(context):
    """Read committed rows directly so a cache hit cannot mask a failed write."""
    statement = select(User.username, User.email).where(User.username.in_(list(context.expected_users)))
    rows = PostgresSQLAlchemyAdapter().execute(statement).all()
    assert dict(rows) == context.expected_users
    logger.info("Verified %d registered users", len(rows))
```

### Running specific scenarios

```bash
# Single feature file
uv run behave features/user_management.feature

# Single scenario by line number
uv run behave features/user_management.feature:4

# By tag
uv run behave --tags=@smoke
```

## Running All Tests

From the ArchiPy repository root, use the Makefile targets below.

```bash
# All BDD scenarios
make behave

# Full check: format + lint + security + BDD
make check
```

---

## See Also

- [Error Handling](error_handling.md) — testing that the right exceptions are raised
- [Redis](adapters/redis.md) — Redis adapter and testing notes
- [Installation](../getting-started/installation.md) — `fakeredis` and `testcontainers` extras
- [FAQ](../community/faq.md) — common testing questions
