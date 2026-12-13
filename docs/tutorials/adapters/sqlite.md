---
title: SQLite Adapter Tutorial
description: Practical examples for using the ArchiPy SQLite adapter.
---

# SQLite Adapter Tutorial

Create a user, read it back, change its address and delete it in one Python process.
The default in-memory database needs no server. Start with [Basic Usage](#basic-usage) after installation
and leave the optional file settings unset for the first run.

## Installation

```bash
uv add "archipy[aiosqlite]"
```

The `aiosqlite` extra installs both the sync and async SQLite adapters with SQLAlchemy.

## Configuration

Configure the SQLite adapter via environment variables or a `SQLiteSQLAlchemyConfig` object.

### Environment Variables

> **Note:** `DATABASE` defaults to `:memory:`. To keep data after the process exits, put a file path in `.env`.

```bash
SQLITE_SQLALCHEMY__DATABASE=./app.db
SQLITE_SQLALCHEMY__ECHO=false
SQLITE_SQLALCHEMY__POOL__SIZE=20
SQLITE_SQLALCHEMY__POOL__TIMEOUT=30
```

### Busy Timeout and Thread Check

```bash
SQLITE_SQLALCHEMY__TIMEOUT=10             # seconds to wait for a lock (sqlite3 timeout, default 5)
SQLITE_SQLALCHEMY__CHECK_SAME_THREAD=false  # sync driver only; the caller must serialize access
```

Unset keeps the sqlite3 defaults. `CHECK_SAME_THREAD` is ignored by the async driver.

### Foreign Keys and In-Memory Databases

SQLite does not enforce foreign keys unless `PRAGMA foreign_keys=ON` runs on each connection, so violations pass
silently by default. Set `FOREIGN_KEYS=true` to run the pragma on every new connection (the default stays `false` to
keep existing behavior):

```bash
SQLITE_SQLALCHEMY__FOREIGN_KEYS=true
```

> **Warning:** With the sync driver, a second thread sees an empty in-memory database. Use a file path
> when several threads share data.

### Direct Configuration

Pass this object as `SQLiteSQLAlchemyAdapter(orm_config=config)` to configure a single adapter.

```python
from archipy.configs.config_template import SQLiteSQLAlchemyConfig

config = SQLiteSQLAlchemyConfig(
    DATABASE="./my_app.db",
    ECHO=False,
)
```

## Basic Usage

Save this as `sqlite_demo.py`. [`BaseEntity`](../../api_reference/models/entities.md) supplies
`created_at`. Define your primary key and expose it as `pk_uuid` so `get_by_uuid()` can locate the row.

```python
# sqlite_demo.py
import logging
from uuid import UUID, uuid4

from sqlalchemy import String
from sqlalchemy.orm import Mapped, Synonym, mapped_column

from archipy.adapters.base.sqlalchemy.atomic import sqlite_sqlalchemy_atomic
from archipy.adapters.sqlite.sqlalchemy.adapters import SQLiteSQLAlchemyAdapter
from archipy.configs.base_config import BaseConfig
from archipy.models.entities.sqlalchemy.base_entities import BaseEntity

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)


class User(BaseEntity):
    """A user with a unique email address."""

    __tablename__ = "users"

    uuid: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    pk_uuid = Synonym("uuid")
    username: Mapped[str] = mapped_column(String(100), unique=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)


BaseConfig.set_global(BaseConfig())
adapter = SQLiteSQLAlchemyAdapter()
BaseEntity.metadata.create_all(adapter.session_manager.engine)


@sqlite_sqlalchemy_atomic
def create_user() -> UUID:
    """Insert a user and return the generated identifier."""
    user = User(username="jo", email="jo@example.com")
    adapter.create(user)
    return user.uuid


@sqlite_sqlalchemy_atomic
def change_email(user_id: UUID) -> None:
    """Update a row loaded in this transaction."""
    user = adapter.get_by_uuid(User, user_id)
    assert isinstance(user, User)
    logger.info("Created %s", user.email)
    user.email = "jo.new@example.com"


@sqlite_sqlalchemy_atomic
def delete_user(user_id: UUID) -> None:
    """Read the committed change and remove the row."""
    user = adapter.get_by_uuid(User, user_id)
    assert isinstance(user, User)
    logger.info("Updated %s", user.email)
    adapter.delete(user)


if __name__ == "__main__":
    user_id = create_user()
    change_email(user_id)
    delete_user(user_id)
    with adapter.get_session() as session:
        logger.info("After deletion %s", session.get(User, user_id))
```

```bash
uv run python sqlite_demo.py
```

Each operation reads the previous transaction’s result. You should see the following lines.

```text
Created jo@example.com
Updated jo.new@example.com
After deletion None
```

## Using Transactions

`@sqlite_sqlalchemy_atomic` commits on success and rolls back if the function raises. Return a UUID or a DTO
when the caller needs data after the transaction ends. The session can expire ORM attributes on commit.

To see rollback, add the following code to the end of `sqlite_demo.py` and run the file again.
The two inserts share one transaction. The second violates the unique username constraint.

```python
from archipy.models.errors import DatabaseConstraintError


@sqlite_sqlalchemy_atomic
def create_duplicate_users() -> None:
    """Try to insert the same username twice."""
    adapter.create(User(username="lee", email="first@example.com"))
    adapter.create(User(username="lee", email="second@example.com"))


try:
    create_duplicate_users()
except DatabaseConstraintError:
    logger.info("Duplicate username rolled back")
```

## Async Operations

Save this second file as `async_sqlite_demo.py` alongside `sqlite_demo.py`. Importing the first file
registers the settings and defines `User`. The async engine has a separate in-memory database, so create
its tables before inserting a row.

```python
# async_sqlite_demo.py
import asyncio
import logging

from archipy.adapters.base.sqlalchemy.atomic import sqlite_sqlalchemy_atomic
from archipy.adapters.sqlite.sqlalchemy.adapters import AsyncSQLiteSQLAlchemyAdapter

from sqlite_demo import User

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)


async def main() -> None:
    """Create a user in an async transaction."""
    adapter = AsyncSQLiteSQLAlchemyAdapter()
    engine = adapter.session_manager.engine

    @sqlite_sqlalchemy_atomic
    async def add_user() -> str:
        """Return the username while the session is open."""
        user = User(username="jane", email="jane@example.com")
        await adapter.create(user)
        return user.username

    try:
        async with engine.begin() as connection:
            await connection.run_sync(User.metadata.create_all)
        logger.info("Created %s", await add_user())
    finally:
        await engine.dispose()


asyncio.run(main())
```

Run `uv run python async_sqlite_demo.py` with the default in-memory settings. Expect `Created jane`.

## Error Handling

A missing row returns `None`. Check for it inside the transaction. To translate a database failure,
catch the specific [database error](../../api_reference/models/errors.md#database-errors) outside the
decorated function so the transaction can roll back. Chain any replacement exception with `raise ... from error`.

## Using with Context Manager

For a batch insert, a session transaction also commits or rolls back as a unit.
This snippet uses `User` and `adapter` from the sync example.

```python
from sqlalchemy import func, select

with adapter.get_session() as session, session.begin():
    session.add_all([
        User(username="kim", email="kim@example.com"),
        User(username="ali", email="ali@example.com"),
    ])
    session.flush()
    count = session.scalar(select(func.count()).select_from(User))
    logger.info("Rows in this transaction %s", count)
```

## Integration with FastAPI

Install `archipy[fastapi]`. Set `SQLITE_SQLALCHEMY__DATABASE=./app.db` in `.env` before importing
the example so FastAPI worker threads use the same file. Save the following as `api.py` beside
`sqlite_demo.py` and run `uv run uvicorn api:app`.

```python
import logging
from uuid import UUID

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, EmailStr

from archipy.adapters.base.sqlalchemy.atomic import sqlite_sqlalchemy_atomic
from archipy.models.errors import DatabaseConstraintError, DatabaseQueryError

from sqlite_demo import User, adapter

# Configure logging
logger = logging.getLogger(__name__)

app = FastAPI()


class UserCreate(BaseModel):
    username: str
    email: EmailStr


class UserResponse(BaseModel):
    uuid: UUID
    username: str
    email: str


@sqlite_sqlalchemy_atomic
def create_user_record(username: str, email: str) -> dict[str, str | UUID]:
    """Create a user inside one transaction and return plain values (entities expire after the commit)."""
    created_user = User(username=username, email=email)
    adapter.create(created_user)
    return {"uuid": created_user.uuid, "username": created_user.username, "email": created_user.email}


@sqlite_sqlalchemy_atomic
def get_user_record(user_id: UUID) -> dict[str, str | UUID] | None:
    """Read a user inside one transaction and return plain values."""
    user = adapter.get_by_uuid(User, user_id)
    if user is None:
        return None
    return {"uuid": user.uuid, "username": user.username, "email": user.email}


# Plain ``def`` handlers: FastAPI runs them in a worker thread, so the blocking sync adapter does not stall the loop
@app.post("/users", response_model=UserResponse)
def create_user(user_data: UserCreate) -> dict[str, str | UUID]:
    """Create a new user."""
    try:
        created_user = create_user_record(user_data.username, user_data.email)
    except DatabaseConstraintError as e:
        logger.warning(f"User already exists: {user_data.username}")
        raise HTTPException(status_code=409, detail="User already exists") from e
    except DatabaseQueryError as e:
        logger.error(f"Failed to create user: {e}")
        raise HTTPException(status_code=500, detail="Database error") from e
    else:
        logger.info(f"User created: {user_data.username}")
        return created_user


@app.get("/users/{user_id}", response_model=UserResponse)
def get_user(user_id: UUID) -> dict[str, str | UUID]:
    """Get a user by ID."""
    try:
        user = get_user_record(user_id)
    except DatabaseQueryError as e:
        logger.error(f"Database query failed: {e}")
        raise HTTPException(status_code=500, detail="Database error") from e
    else:
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")
        logger.info(f"User retrieved: {user['username']}")
        return user
```

## See Also

- [Error Handling](../error_handling.md) — Exception handling patterns with proper chaining
- [Configuration Management](../config_management.md) — SQLite configuration setup
- [BDD Testing](../testing_strategy.md) — Testing database operations
- [PostgreSQL Adapter](postgres.md) — Similar patterns for PostgreSQL
- [SQLAlchemy Search Totals](sqlalchemy.md) — Cheap totals for paginated searches, count threshold and count cache
- [SQLAlchemy Decorators](../helpers/decorators.md#sqlalchemy-transaction-decorators) — Transaction decorator usage
- BDD feature files — [`atomic_transactions_sqlite.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/atomic_transactions_sqlite.feature), [`atomic_transactions_apm_sqlite.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/atomic_transactions_apm_sqlite.feature)
- [API Reference](../../api_reference/adapters/sqlite.md) — Full SQLite adapter API documentation
