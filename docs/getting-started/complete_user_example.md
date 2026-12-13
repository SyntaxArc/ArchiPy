---
title: Complete User Example
description: End-to-end ArchiPy application — entities, DTOs, adapters, repository, logic, DI container, FastAPI service, and entry point for a User domain.
---

# Complete User Example

This page walks through every layer of a real ArchiPy application for a **User** domain, from the database
entity all the way to the FastAPI endpoint and `manage.py`. Each section corresponds to one layer in the
[four-layer architecture](../getting-started/concepts.md).

---

## Local setup

Start [Redis](quickstart.md#prerequisites) and a disposable PostgreSQL instance. The password below is for this local demo only.

```bash
uv init --python 3.14 my_service
cd my_service
uv add "archipy[fastapi,dependency-injection,postgres,sqlalchemy,redis]" click uvicorn email-validator
docker run --rm -d --name user-demo-db -p 127.0.0.1:5432:5432 -e POSTGRES_PASSWORD=docs postgres:18-alpine
export POSTGRES_SQLALCHEMY__POSTGRES_DSN=postgresql+psycopg://postgres:docs@127.0.0.1:5432/postgres
export PYTHONPATH=my_app
```

Save each Python block under `my_app/` using the path in its first comment, except for `manage.py`,
which belongs at the project root. Keep the exports in the shell that runs the server.

## Project Layout

```text
project-root/
├── my_app/
│   ├── configs/
│   │   ├── app_config.py
│   │   └── containers.py
│   ├── models/
│   │   ├── dtos/
│   │   │   └── user/
│   │   │       ├── domain/v1/user_dtos.py      # versioned — cross service boundary
│   │   │       └── repository/user_dtos.py     # internal — never versioned
│   │   ├── entities/user.py
│   │   └── errors/user_errors.py
│   ├── repositories/
│   │   └── user/
│   │       ├── adapters/
│   │       │   ├── user_db_adapter.py
│   │       │   └── user_cache_adapter.py
│   │       └── user_repository.py
│   ├── logics/
│   │   └── user/
│   │       ├── user_registration_logic.py
│   │       └── user_query_logic.py
│   └── services/
│       └── user/v1/user_service.py
│
├── features/                           # BDD acceptance tests (behave)
│   ├── user_registration.feature
│   ├── steps/
│   │   └── user_steps.py
│   ├── scenario_context.py
│   ├── scenario_context_pool_manager.py
│   └── environment.py
│
└── manage.py                           # CLI entry point — click commands
```

---

## Request lifecycle

The container supplies the registration logic, repository and adapters. The atomic decorator
wraps the logic call. A failed registration rolls back before the service returns an error.

```mermaid
sequenceDiagram
    participant API as FastAPI
    participant DI as UserContainer
    participant L as Registration logic
    participant R as Repository
    participant DB as PostgreSQL
    API->>DI: Resolve registration logic
    DI-->>API: Wired logic
    API->>L: Register user
    L->>DB: Begin transaction
    L->>R: Search by username
    R->>DB: SELECT
    alt Username available
        L->>R: Create user
        R->>DB: INSERT
        L->>DB: Commit
        L-->>API: User DTO (201)
    else Username taken
        L->>DB: Roll back
        L-->>API: UserAlreadyExistsError (409)
    end
```

## Configuration

```python
# configs/app_config.py
from archipy.configs.base_config import BaseConfig
from archipy.configs.environment_type import EnvironmentType


class AppConfig(BaseConfig):
    """Application-specific configuration.

    All ArchiPy sections (REDIS, POSTGRES, FASTAPI, …) are inherited from BaseConfig.
    APP_NAME is synced into nested identity fields by BaseConfig.customize().
    Override `customize` for other app-specific defaults after loading.
    """

    APP_NAME: str = "my-service"

    def customize(self) -> None:
        """Apply app-specific configuration overrides."""
        super().customize()
        self.FASTAPI.SERVE_HOST = "127.0.0.1"
        self.FASTAPI.SERVE_PORT = 8000
        self.UVICORN.RELOAD = self.ENVIRONMENT == EnvironmentType.LOCAL


config = AppConfig()
BaseConfig.set_global(config)
```

---

## Entity

```python
# models/entities/user.py
import uuid

from sqlalchemy import String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Synonym, mapped_column

from archipy.models.entities.sqlalchemy.base_entities import BaseEntity


class User(BaseEntity):
    """User domain entity."""

    __tablename__ = "users"

    user_uuid = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    pk_uuid = Synonym("user_uuid")

    username = mapped_column(String(100), unique=True, nullable=False)
    email = mapped_column(String(255), unique=True, nullable=False)
```

---

## DTOs

DTOs are split into two groups:

| Group          | Purpose                                       | Location                     | Versioned? |
|----------------|-----------------------------------------------|------------------------------|------------|
| **Domain**     | Cross the service boundary (client ↔ service) | `dtos/{domain}/domain/v{n}/` | Yes        |
| **Repository** | Internal (logic ↔ repository ↔ adapter)       | `dtos/{domain}/repository/`  | No         |

```python
# models/dtos/user/domain/v1/user_dtos.py
from uuid import UUID

from pydantic import EmailStr

from archipy.models.dtos.base_dtos import BaseDTO


class UserRegistrationInputDTO(BaseDTO):
    """Incoming registration request from the client."""

    username: str
    email: EmailStr


class UserRegistrationOutputDTO(BaseDTO):
    """Response returned to the client after registration."""

    id: str
    username: str
    email: EmailStr


class UserGetInputDTO(BaseDTO):
    """Request to retrieve a single user by ID."""

    user_id: UUID


class UserGetOutputDTO(BaseDTO):
    """Response for a single user lookup."""

    id: str
    username: str
    email: EmailStr


class UserSearchInputDTO(BaseDTO):
    """Search filters from the client."""

    username: str | None = None
    limit: int = 20


class UserSearchOutputDTO(BaseDTO):
    """Paginated search results returned to the client."""

    users: list["UserSummaryOutputDTO"]


class UserSummaryOutputDTO(BaseDTO):
    """Compact user representation used inside search results."""

    id: str
    username: str
    email: EmailStr
```

```python
# models/dtos/user/repository/user_dtos.py
from uuid import UUID

from pydantic import EmailStr

from archipy.models.dtos.base_dtos import BaseDTO


class CreateUserCommandDTO(BaseDTO):
    """Command DTO for creating a new user record."""

    username: str
    email: EmailStr


class GetUserByIdQueryDTO(BaseDTO):
    """Query DTO for retrieving a single user by UUID."""

    user_id: UUID


class SearchUsersQueryDTO(BaseDTO):
    """Query DTO for searching users by optional username filter."""

    username: str | None = None
    limit: int = 20


class UserResponseDTO(BaseDTO):
    """Internal result DTO returned from the repository layer."""

    id: str
    username: str
    email: EmailStr
```

---

## Custom Error

```python
# models/errors/user_errors.py
from archipy.models.errors import AlreadyExistsError


class UserAlreadyExistsError(AlreadyExistsError):
    """Raised when a registration attempt uses a username that already exists."""
```

---

## Domain Adapters

Domain adapters wrap an ArchiPy base adapter and own all entity construction and query logic for a
single aggregate.

```python
# repositories/user/adapters/user_db_adapter.py
import logging
from uuid import UUID, uuid4

from sqlalchemy import select

from archipy.adapters.postgres.sqlalchemy.adapters import PostgresSQLAlchemyAdapter

from models.dtos.user.repository.user_dtos import CreateUserCommandDTO, SearchUsersQueryDTO, UserResponseDTO
from models.entities.user import User

logger = logging.getLogger(__name__)


class UserDBAdapter:
    """Wraps PostgresSQLAlchemyAdapter for the User aggregate."""

    def __init__(self, db: PostgresSQLAlchemyAdapter) -> None:
        self._adapter = db

    def create_user(self, command: CreateUserCommandDTO) -> UserResponseDTO:
        """Persist a new User entity and return a response DTO.

        Args:
            command: Create command with username and email.

        Returns:
            Response DTO for the newly created user.
        """
        user = User(user_uuid=uuid4(), username=command.username, email=command.email)
        created = self._adapter.create(user)
        logger.debug("Created user %s", created.user_uuid)
        return UserResponseDTO(id=str(created.user_uuid), username=created.username, email=created.email)

    def get_user_by_id(self, query: "GetUserByIdQueryDTO") -> UserResponseDTO | None:
        """Retrieve a User by UUID.

        Args:
            query: Query with the target user UUID.

        Returns:
            Response DTO, or None if not found.
        """
        from models.dtos.user.repository.user_dtos import GetUserByIdQueryDTO  # noqa: PLC0415

        user = self._adapter.get_by_uuid(User, query.user_id)
        if not user:
            return None
        return UserResponseDTO(id=str(user.user_uuid), username=user.username, email=user.email)

    def search_users(self, query: SearchUsersQueryDTO) -> list[UserResponseDTO]:
        """Search users by optional username filter.

        Args:
            query: Search filters.

        Returns:
            List of matching response DTOs.
        """
        statement = select(User).limit(query.limit)
        if query.username is not None:
            statement = statement.where(User.username == query.username)
        users = self._adapter.execute(statement).scalars()
        return [UserResponseDTO(id=str(u.user_uuid), username=u.username, email=u.email) for u in users]
```

```python
# repositories/user/adapters/user_cache_adapter.py
import logging

from archipy.adapters.redis.ports import RedisPort

from models.dtos.user.repository.user_dtos import UserResponseDTO

logger = logging.getLogger(__name__)

_USER_TTL = 3600  # seconds


class UserCacheAdapter:
    """Cache adapter for the User aggregate — wraps a RedisPort implementation."""

    def __init__(self, cache: RedisPort) -> None:
        self._cache = cache

    def get_user(self, user_id: str) -> UserResponseDTO | None:
        """Read a cached user response DTO.

        Args:
            user_id: String UUID of the user.

        Returns:
            Cached UserResponseDTO, or None on cache miss.
        """
        import json  # noqa: PLC0415

        raw = self._cache.get(f"user:{user_id}")
        if raw is None:
            return None
        logger.debug("Cache hit for user %s", user_id)
        return UserResponseDTO.model_validate(json.loads(raw))

    def set_user(self, user_id: str, response: UserResponseDTO) -> None:
        """Write a user response DTO to the cache.

        Args:
            user_id: String UUID used as cache key suffix.
            response: DTO to serialise and store.
        """
        self._cache.set(f"user:{user_id}", response.model_dump_json(), ex=_USER_TTL)
        logger.debug("Cached user %s for %ds", user_id, _USER_TTL)
```

---

## Repository

```python
# repositories/user/user_repository.py
import logging

from models.dtos.user.repository.user_dtos import (
    CreateUserCommandDTO,
    GetUserByIdQueryDTO,
    SearchUsersQueryDTO,
    UserResponseDTO,
)
from repositories.user.adapters.user_cache_adapter import UserCacheAdapter
from repositories.user.adapters.user_db_adapter import UserDBAdapter

logger = logging.getLogger(__name__)


class UserRepository:
    """Orchestrates DB and cache adapters for the User aggregate."""

    def __init__(self, db_adapter: UserDBAdapter, cache_adapter: UserCacheAdapter) -> None:
        self._db = db_adapter
        self._cache = cache_adapter

    def create_user(self, command: CreateUserCommandDTO) -> UserResponseDTO:
        """Create a user. Populate the cache on the first read after commit.

        Args:
            command: Create command with username and email.

        Returns:
            Response DTO for the new user.
        """
        return self._db.create_user(command)

    def get_user_by_id(self, query: GetUserByIdQueryDTO) -> UserResponseDTO | None:
        """Return a user by ID, reading from cache first.

        Args:
            query: Query with the target user UUID.

        Returns:
            Response DTO, or None if the user does not exist.
        """
        cached = self._cache.get_user(str(query.user_id))
        if cached:
            return cached
        response = self._db.get_user_by_id(query)
        if response:
            self._cache.set_user(response.id, response)
        return response

    def search_users(self, query: SearchUsersQueryDTO) -> list[UserResponseDTO]:
        """Search users by optional username filter (always hits the DB).

        Args:
            query: Search filters.

        Returns:
            List of matching response DTOs.
        """
        return self._db.search_users(query)
```

---

## Logic Layer

```python
# logics/user/user_registration_logic.py
import logging

from archipy.adapters.base.sqlalchemy.atomic import postgres_sqlalchemy_atomic

from models.dtos.user.domain.v1.user_dtos import UserRegistrationInputDTO, UserRegistrationOutputDTO
from models.dtos.user.repository.user_dtos import CreateUserCommandDTO, SearchUsersQueryDTO
from models.errors.user_errors import UserAlreadyExistsError
from repositories.user.user_repository import UserRepository

logger = logging.getLogger(__name__)


class UserRegistrationLogic:
    """Business logic for registering new users."""

    def __init__(self, user_repository: UserRepository) -> None:
        self._repo = user_repository

    @postgres_sqlalchemy_atomic
    def register_user(self, input_dto: UserRegistrationInputDTO) -> UserRegistrationOutputDTO:
        """Validate uniqueness and persist a new user.

        Args:
            input_dto: Registration data from the service layer.

        Returns:
            Output DTO for the newly created user.

        Raises:
            UserAlreadyExistsError: If the username is already taken.
        """
        existing = self._repo.search_users(SearchUsersQueryDTO(username=input_dto.username, limit=1))
        if existing:
            raise UserAlreadyExistsError(
                resource_type="user",
                additional_data={"username": input_dto.username},
            )
        created = self._repo.create_user(
            CreateUserCommandDTO(username=input_dto.username, email=input_dto.email),
        )
        return UserRegistrationOutputDTO(id=created.id, username=created.username, email=created.email)
```

```python
# logics/user/user_query_logic.py
import logging

from archipy.adapters.base.sqlalchemy.atomic import postgres_sqlalchemy_atomic
from archipy.models.errors import NotFoundError

from models.dtos.user.domain.v1.user_dtos import (
    UserGetInputDTO,
    UserGetOutputDTO,
    UserSearchInputDTO,
    UserSearchOutputDTO,
    UserSummaryOutputDTO,
)
from models.dtos.user.repository.user_dtos import GetUserByIdQueryDTO, SearchUsersQueryDTO
from repositories.user.user_repository import UserRepository

logger = logging.getLogger(__name__)


class UserQueryLogic:
    """Business logic for querying user data."""

    def __init__(self, user_repository: UserRepository) -> None:
        self._repo = user_repository

    @postgres_sqlalchemy_atomic
    def get_user_by_id(self, input_dto: UserGetInputDTO) -> UserGetOutputDTO:
        """Retrieve a user by ID.

        Args:
            input_dto: Contains the UUID of the user.

        Returns:
            Output DTO for the matched user.

        Raises:
            NotFoundError: If no user with the given ID exists.
        """
        user = self._repo.get_user_by_id(GetUserByIdQueryDTO(user_id=input_dto.user_id))
        if not user:
            raise NotFoundError(resource_type="user", additional_data={"user_id": str(input_dto.user_id)})
        return UserGetOutputDTO(id=user.id, username=user.username, email=user.email)

    @postgres_sqlalchemy_atomic
    def search_users(self, input_dto: UserSearchInputDTO) -> UserSearchOutputDTO:
        """Search users by optional username filter.

        Args:
            input_dto: Search filters from the service layer.

        Returns:
            Output DTO wrapping the list of matched users.
        """
        results = self._repo.search_users(SearchUsersQueryDTO(username=input_dto.username, limit=input_dto.limit))
        return UserSearchOutputDTO(
            users=[UserSummaryOutputDTO(id=u.id, username=u.username, email=u.email) for u in results],
        )
```

---

## DI Container

```python
# configs/containers.py
import configs.app_config  # noqa: F401 — importing triggers BaseConfig.set_global

from dependency_injector import containers, providers

from archipy.adapters.postgres.sqlalchemy.adapters import PostgresSQLAlchemyAdapter
from archipy.adapters.redis.adapters import RedisAdapter

from logics.user.user_query_logic import UserQueryLogic
from logics.user.user_registration_logic import UserRegistrationLogic
from repositories.user.adapters.user_cache_adapter import UserCacheAdapter
from repositories.user.adapters.user_db_adapter import UserDBAdapter
from repositories.user.user_repository import UserRepository


class UserContainer(containers.DeclarativeContainer):
    """Wires the User domain dependency graph as thread-safe singletons."""

    _postgres: providers.Provider[PostgresSQLAlchemyAdapter] = providers.ThreadSafeSingleton(
        PostgresSQLAlchemyAdapter,
    )

    _redis: providers.Provider[RedisAdapter] = providers.ThreadSafeSingleton(
        RedisAdapter,
    )

    _db_adapter: providers.Provider[UserDBAdapter] = providers.ThreadSafeSingleton(
        UserDBAdapter,
        db=_postgres,
    )

    _cache_adapter: providers.Provider[UserCacheAdapter] = providers.ThreadSafeSingleton(
        UserCacheAdapter,
        cache=_redis,
    )

    _repository: providers.Provider[UserRepository] = providers.ThreadSafeSingleton(
        UserRepository,
        db_adapter=_db_adapter,
        cache_adapter=_cache_adapter,
    )

    registration_logic: providers.Provider[UserRegistrationLogic] = providers.ThreadSafeSingleton(
        UserRegistrationLogic,
        user_repository=_repository,
    )

    query_logic: providers.Provider[UserQueryLogic] = providers.ThreadSafeSingleton(
        UserQueryLogic,
        user_repository=_repository,
    )
```

---

## FastAPI Service

```python
# services/user/v1/user_service.py
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from archipy.models.errors import NotFoundError

from configs.containers import UserContainer
from logics.user.user_query_logic import UserQueryLogic
from logics.user.user_registration_logic import UserRegistrationLogic
from models.dtos.user.domain.v1.user_dtos import (
    UserGetInputDTO,
    UserGetOutputDTO,
    UserRegistrationInputDTO,
    UserRegistrationOutputDTO,
)
from models.errors.user_errors import UserAlreadyExistsError

logger = logging.getLogger(__name__)


def create_router(container: UserContainer) -> APIRouter:
    """Build the versioned user router wired to the given DI container.

    Args:
        container: The DI container providing logic instances.

    Returns:
        A configured APIRouter for the User domain.
    """
    router = APIRouter(prefix="/api/v1/users", tags=["users-v1"])

    @router.post("/", response_model=UserRegistrationOutputDTO, status_code=201)
    def register_user(
            input_dto: UserRegistrationInputDTO,
            registration_logic: UserRegistrationLogic = Depends(lambda: container.registration_logic()),
    ) -> UserRegistrationOutputDTO:
        """Register a new user.

        Args:
            input_dto: Registration payload from the client.
            registration_logic: Injected by the DI container.

        Returns:
            Output DTO for the newly created user.

        Raises:
            HTTPException: 409 if the username is already taken.
        """
        try:
            return registration_logic.register_user(input_dto)
        except UserAlreadyExistsError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e

    @router.get("/{user_id}", response_model=UserGetOutputDTO)
    def get_user(
            user_id: str,
            query_logic: UserQueryLogic = Depends(lambda: container.query_logic()),
    ) -> UserGetOutputDTO:
        """Retrieve a user by ID.

        Args:
            user_id: String representation of the user's UUID.
            query_logic: Injected by the DI container.

        Returns:
            Output DTO for the matched user.

        Raises:
            HTTPException: 404 if no user with the given ID exists.
            HTTPException: 400 if the user_id is not a valid UUID.
        """
        try:
            return query_logic.get_user_by_id(UserGetInputDTO(user_id=UUID(user_id)))
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except ValueError as e:
            raise HTTPException(status_code=400, detail="Invalid user ID format") from e

    return router
```

---

## Entry Point: `manage.py`

```python
# manage.py
import click
import uvicorn

import configs.app_config  # noqa: F401 — triggers BaseConfig.set_global
from archipy.configs.base_config import BaseConfig
from archipy.helpers.utils.app_utils import AppUtils
from configs.containers import UserContainer
from services.user.v1.user_service import create_router as create_user_v1_router


def create_app():
    """Create and configure the FastAPI application."""
    user_container = UserContainer()
    app = AppUtils.create_fastapi_app()
    app.include_router(create_user_v1_router(user_container))
    return app


@click.group()
def cli():
    """Management commands for my_app."""


@cli.command()
def init_db() -> None:
    """Create missing tables in the disposable demo database."""
    from sqlalchemy import create_engine
    from models.entities.user import User

    engine = create_engine(str(BaseConfig.global_config().POSTGRES_SQLALCHEMY.POSTGRES_DSN))
    try:
        User.metadata.create_all(engine)
    finally:
        engine.dispose()


@cli.command()
@click.option("--host", default=None, show_default=True, help="Bind host (defaults to FASTAPI.SERVE_HOST).")
@click.option("--port", default=None, type=int, show_default=True, help="Bind port (defaults to FASTAPI.SERVE_PORT).")
@click.option("--reload/--no-reload", default=None, help="Enable auto-reload (defaults to UVICORN.RELOAD).")
def run(host: str | None, port: int | None, reload: bool | None) -> None:
    """Start the FastAPI development server."""
    config = BaseConfig.global_config()
    serve_host = host or config.FASTAPI.SERVE_HOST
    serve_port = port or config.FASTAPI.SERVE_PORT
    serve_reload = config.UVICORN.RELOAD if reload is None else reload
    uvicorn.run(
        "manage:create_app",
        factory=True,
        **AppUtils.uvicorn_config(config, host=serve_host, port=serve_port, reload=serve_reload),
    )


if __name__ == "__main__":
    cli()
```

Once PostgreSQL is ready, create the tables and start the server. Use migrations for existing databases.

```bash
uv run python manage.py init-db
uv run python manage.py run
```

In another terminal, register a user. Expect HTTP 201. Copy the returned `id` into the GET request.
The first lookup fills Redis. Repeat the POST to check the HTTP 409 response.

```bash
curl -i http://127.0.0.1:8000/api/v1/users/ -H 'Content-Type: application/json' \
  -d '{"username":"ada","email":"ada@example.org"}'
curl -i http://127.0.0.1:8000/api/v1/users/USER_ID
```

Stop the server with Ctrl+C. Run `docker stop user-demo-db` to discard the demo database.

> **Note:** `AppUtils.uvicorn_config` builds the Uvicorn keyword arguments from the `UVICORN` config section
> (`PROXY_HEADERS`, `FORWARDED_ALLOW_IPS`, timeouts, workers, WebSocket and TLS settings). With `PROXY_HEADERS` enabled,
> Uvicorn rewrites `request.client.host` from trusted `X-Forwarded-For` headers before your application runs. For HTTP rate limiting, use [fastapi-redis-sdk](https://github.com/redis/fastapi-redis-sdk)
> — see [Interceptors — FastAPI Rate Limiting](../tutorials/helpers/interceptors.md#fastapi-rate-limiting).

---

## See Also

- [Operating a User Service](../tutorials/production.md) — deployment and troubleshooting
- [Concepts](concepts.md) — four-layer architecture and import rules
- [Project Structure](project_structure.md) — reference folder layout
- [Dependency Injection](../tutorials/dependency_injection.md) — DI container patterns in depth
- [Configuration Management](../tutorials/config_management.md) — environment variables and `.env` files
- [Error Handling](../tutorials/error_handling.md) — custom errors and HTTP mapping
- [Testing Strategy](../tutorials/testing_strategy.md) — BDD testing with mock adapters
