---
title: MySQL Adapter Tutorial
description: Practical examples for using the ArchiPy MySQL adapter.
---

# MySQL Adapter Tutorial

This example demonstrates how to use the MySQL adapter for database operations with proper exception handling and
Python 3.14 type hints.

## Installation

```bash
uv add "archipy[mysql,sqlalchemy]"
```

For the async example, install `archipy[mysql-async]`. Use a development database where
your account can create tables. Supply `MYSQL_SQLALCHEMY__PASSWORD` through the process environment.

## Configuration

Configure the MySQL adapter via environment variables or a `MySQLSQLAlchemyConfig` object.

### Environment Variables

!!! warning
    Keep `MYSQL_SQLALCHEMY__PASSWORD` out of source control. Load it from the environment or a secrets store, and use
    the placeholder values below for local development only.

```bash
MYSQL_SQLALCHEMY__HOST=localhost
MYSQL_SQLALCHEMY__PORT=3306
MYSQL_SQLALCHEMY__USERNAME=app
MYSQL_SQLALCHEMY__DATABASE=app_db
MYSQL_SQLALCHEMY__POOL__SIZE=20
MYSQL_SQLALCHEMY__ECHO=false
```

### TLS

By default no TLS options are passed and the driver default applies. Set `SSL_MODE` to enforce or verify TLS for both
the sync (`pymysql`) and async (`asyncmy`) managers. ArchiPy builds an `ssl.SSLContext` from these fields.

```bash
MYSQL_SQLALCHEMY__SSL_MODE=verify_identity      # required, verify_ca or verify_identity
MYSQL_SQLALCHEMY__SSL_CA=/etc/ssl/db-ca.pem     # default: the system trust store
# Client certificate (mutual TLS): set both or neither
MYSQL_SQLALCHEMY__SSL_CERT=/etc/ssl/client.pem
MYSQL_SQLALCHEMY__SSL_KEY=/etc/ssl/client.key
```

!!! warning
    `required` encrypts the connection but does not verify the server. Use `verify_ca` to verify the certificate and
    `verify_identity` to also check the host name. `SSL_CA`, `SSL_CERT` and `SSL_KEY` need `SSL_MODE` to be set.

### Timeouts

Every option is optional; unset keeps the driver and server defaults.

```bash
MYSQL_SQLALCHEMY__CONNECT_TIMEOUT=10             # seconds to establish the connection
MYSQL_SQLALCHEMY__READ_TIMEOUT=30                # seconds to wait for a read
MYSQL_SQLALCHEMY__WRITE_TIMEOUT=30               # seconds to wait for a write (sync driver only)
MYSQL_SQLALCHEMY__STATEMENT_TIMEOUT_MS=30000     # session max_execution_time (0 disables)
MYSQL_SQLALCHEMY__LOCK_WAIT_TIMEOUT_SECONDS=10   # session innodb_lock_wait_timeout
```

The connect, read and write timeouts are driver options. The statement and lock timeouts are set per connection with
`init_command` (`SET SESSION ...`).

!!! note
    `asyncmy` has no write timeout, so the async manager ignores `WRITE_TIMEOUT`. `max_execution_time` only limits
    read-only `SELECT` statements and does not exist on MariaDB.

### Direct Configuration

```python
import os

from archipy.configs.config_template import MySQLSQLAlchemyConfig

config = MySQLSQLAlchemyConfig(
    HOST="localhost",
    PORT=3306,
    USERNAME="app",
    PASSWORD=os.environ["MYSQL_SQLALCHEMY__PASSWORD"],
    DATABASE="app_db",
)
```

## Basic Usage

Save the connection settings in `.env` for the default adapter. To use the direct configuration
above, pass `orm_config=config` to the adapter constructor.

```python
import logging
from uuid import uuid4

from sqlalchemy import Column, String, Uuid
from sqlalchemy.orm import Synonym

from archipy.adapters.mysql.sqlalchemy.adapters import MySQLSQLAlchemyAdapter
from archipy.configs.base_config import BaseConfig
from archipy.models.entities.sqlalchemy.base_entities import BaseEntity
from archipy.models.errors import DatabaseConnectionError, DatabaseQueryError

# Configure logging
logger = logging.getLogger(__name__)


# Define a model
class User(BaseEntity):
    __tablename__ = "users"

    # BaseEntity requires a pk_uuid synonym that points at the primary key column
    uuid = Column(Uuid, primary_key=True, default=uuid4)
    pk_uuid = Synonym("uuid")
    username = Column(String(100), unique=True)
    email = Column(String(255), unique=True)


# Create adapter
BaseConfig.set_global(BaseConfig())
try:
    adapter = MySQLSQLAlchemyAdapter()
except DatabaseConnectionError as e:
    logger.error(f"Failed to create adapter: {e}")
    raise
else:
    logger.info("MySQL adapter created successfully")

# Create tables
try:
    BaseEntity.metadata.create_all(adapter.session_manager.engine)
except DatabaseQueryError as e:
    logger.error(f"Failed to create tables: {e}")
    raise
else:
    logger.info("Database tables created")

# Basic operations
try:
    with adapter.get_session() as session:
        # Create
        user = User(username="john_doe", email="john@example.com")
        session.add(user)
        session.commit()
        session.refresh(user)

        # Read
        from sqlalchemy import select
        stmt = select(User).where(User.username == "john_doe")
        found_user = session.execute(stmt).scalar_one_or_none()
        if found_user:
            logger.info(f"User email: {found_user.email}")  # john@example.com

            # Update
            found_user.email = "john.doe@example.com"
            session.commit()

            # Delete
            session.delete(found_user)
            session.commit()
except DatabaseQueryError as e:
    logger.error(f"Database operation failed: {e}")
    raise
except DatabaseConnectionError as e:
    logger.error(f"Database connection failed: {e}")
    raise
else:
    logger.info("All database operations completed successfully")
```

## Using Transactions

```python
import logging

from archipy.adapters.base.sqlalchemy.atomic import mysql_sqlalchemy_atomic
from archipy.models.errors import DatabaseQueryError

# Configure logging
logger = logging.getLogger(__name__)


@mysql_sqlalchemy_atomic
def create_user_with_profile(username: str, email: str, profile_data: dict[str, str]) -> User:
    """Create a user and profile in a single transaction.

    Args:
        username: User's username
        email: User's email address
        profile_data: Profile information dictionary

    Returns:
        Created user object

    Raises:
        DatabaseQueryError: If database operation fails
    """
    user = User(username=username, email=email)
    adapter.create(user)

    profile = Profile(user_id=user.uuid, **profile_data)  # type: ignore[name-defined]
    adapter.create(profile)

    logger.info(f"User and profile created: {username}")
    return user
```

## Async Operations

```python
import asyncio
import logging

from archipy.adapters.mysql.sqlalchemy.adapters import AsyncMySQLSQLAlchemyAdapter
from archipy.adapters.base.sqlalchemy.atomic import mysql_sqlalchemy_atomic
from archipy.models.errors import DatabaseConnectionError, DatabaseQueryError

# Configure logging
logger = logging.getLogger(__name__)


async def main() -> None:
    """Main async function demonstrating MySQL async operations."""
    try:
        adapter = AsyncMySQLSQLAlchemyAdapter()
    except DatabaseConnectionError as e:
        logger.error(f"Failed to create async adapter: {e}")
        raise
    else:
        logger.info("Async MySQL adapter created")

    @mysql_sqlalchemy_atomic
    async def create_user_async(username: str, email: str) -> User:
        """Create a user asynchronously.

        Args:
            username: User's username
            email: User's email address

        Returns:
            Created user object

        Raises:
            DatabaseQueryError: If database operation fails
        """
        try:
            user = User(username=username, email=email)
            result = await adapter.create(user)
        except DatabaseQueryError as e:
            logger.error(f"Failed to create user: {e}")
            raise
        else:
            logger.info(f"User created: {username}")
            return result

    try:
        user = await create_user_async("jane_doe", "jane@example.com")
    except (DatabaseQueryError, DatabaseConnectionError) as e:
        logger.error(f"Async operation failed: {e}")
        raise
    else:
        logger.info(f"Created user: {user.username}")  # jane_doe


# Run async operations
asyncio.run(main())
```

## Error Handling

```python
import logging
from uuid import UUID

from archipy.models.errors import (
    DatabaseConstraintError,
    DatabaseConnectionError,
    DatabaseQueryError,
    NotFoundError,
)

# Configure logging
logger = logging.getLogger(__name__)


def get_user_by_id(user_id: UUID) -> User | None:
    """Get a user by their UUID.

    Args:
        user_id: User's unique identifier

    Returns:
        User object if found, None otherwise

    Raises:
        NotFoundError: If user doesn't exist
        DatabaseQueryError: If database query fails
        DatabaseConnectionError: If database connection fails
    """
    try:
        user = adapter.get_by_uuid(User, user_id)
    except (DatabaseQueryError, DatabaseConnectionError) as e:
        logger.error(f"Failed to get user: {e}")
        raise
    else:
        if not user:
            raise NotFoundError(
                resource_type="user",
                additional_data={"user_id": str(user_id)},
            )
        logger.info(f"User retrieved: {user.username}")
        return user
```

## Integration with FastAPI

```python
import logging
from uuid import UUID

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, EmailStr

from archipy.adapters.base.sqlalchemy.atomic import mysql_sqlalchemy_atomic
from archipy.adapters.mysql.sqlalchemy.adapters import MySQLSQLAlchemyAdapter
from archipy.models.errors import DatabaseConstraintError, DatabaseQueryError

# Configure logging
logger = logging.getLogger(__name__)

app = FastAPI()
adapter = MySQLSQLAlchemyAdapter()


class UserCreate(BaseModel):
    username: str
    email: EmailStr


class UserResponse(BaseModel):
    uuid: UUID
    username: str
    email: str


@mysql_sqlalchemy_atomic
def create_user_record(username: str, email: str) -> dict[str, str | UUID]:
    """Create a user inside one transaction and return plain values (entities expire after the commit)."""
    created_user = adapter.create(User(username=username, email=email))
    return {"uuid": created_user.uuid, "username": created_user.username, "email": created_user.email}


@mysql_sqlalchemy_atomic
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
- [Configuration Management](../config_management.md) — MySQL configuration setup
- [BDD Testing](../testing_strategy.md) — Testing database operations
- [PostgreSQL Adapter](postgres.md) — Similar patterns for PostgreSQL
- [SQLAlchemy Search Totals](sqlalchemy.md) — Cheap totals for paginated searches, count threshold and count cache
- [SQLAlchemy Decorators](../helpers/decorators.md#sqlalchemy-transaction-decorators) — Transaction decorator usage
- BDD feature files — [`atomic_transactions_mysql.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/atomic_transactions_mysql.feature), [`atomic_transactions_apm_mysql.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/atomic_transactions_apm_mysql.feature)
- [API Reference](../../api_reference/adapters/mysql.md) — Full MySQL adapter API documentation
