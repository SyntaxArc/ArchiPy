---
title: Utilities
description: Practical examples for using ArchiPy utility functions.
---

# Utilities

Examples of ArchiPy's utility functions:

## Datetime Utils

Work with dates and times consistently:

```python
import logging

from archipy.helpers.utils.datetime_utils import DatetimeUtils

# Configure logging
logger = logging.getLogger(__name__)

# Get current UTC time
now = DatetimeUtils.get_datetime_utc_now()

# Format for storage/transmission
date_str = DatetimeUtils.get_string_datetime_from_datetime(now)

# Parse date string
parsed = DatetimeUtils.get_datetime_from_string_datetime(date_str)

# Convert to Jalali (Persian) calendar
jalali_date = DatetimeUtils.convert_to_jalali(now)

# Check if date is a holiday in Iran
is_holiday = DatetimeUtils.is_holiday_in_iran(now)
logger.info(f"Is holiday: {is_holiday}")
```

## JWT Utils

Generate and verify JWT tokens:

```python
import logging
from uuid import uuid4

from archipy.helpers.utils.jwt_utils import JWTUtils
from archipy.models.errors import InvalidTokenError, TokenExpiredError

# Configure logging
logger = logging.getLogger(__name__)

# Generate a user access token
user_id = uuid4()
access_token = JWTUtils.create_access_token(user_id)

# Generate a refresh token with additional claims
additional_claims = {"user_role": "admin", "permissions": ["read", "write"]}
refresh_token = JWTUtils.create_refresh_token(user_id, additional_claims=additional_claims)

# Verify a token
try:
    payload = JWTUtils.verify_access_token(access_token)
except (InvalidTokenError, TokenExpiredError) as e:
    logger.error(f"Invalid token: {e}")
    raise
else:
    logger.info(f"Token valid for user: {payload['sub']}")

# Get token expiration time
expiry = JWTUtils.get_token_expiry(access_token)
logger.debug(f"Token expires at: {expiry}")

# Extract user UUID from token payload
user_uuid = JWTUtils.extract_user_uuid(payload)
```

## Password Utils

Secure password handling:

```python
import logging

from archipy.helpers.utils.password_utils import PasswordUtils
from archipy.models.errors import InvalidPasswordError

# Configure logging
logger = logging.getLogger(__name__)

# Hash a password
password = "SecureP@ssword123"
hashed = PasswordUtils.hash_password(password)

# Verify password
is_valid = PasswordUtils.verify_password(password, hashed)
logger.info(f"Password valid: {is_valid}")

# Generate a secure password that meets policy requirements
secure_password = PasswordUtils.generate_password()
logger.info(f"Generated password: {secure_password}")

# Validate a password against policy
try:
    PasswordUtils.validate_password(password)
except InvalidPasswordError as e:
    requirements = e.additional_data.get("requirements", [])
    logger.warning(f"Invalid password. Requirements not met: {requirements}")
    raise
else:
    logger.info("Password meets policy requirements")

# Check password against history
password_history = [hashed]  # Previous password hashes
try:
    PasswordUtils.validate_password_history("NewSecureP@ssword123", password_history)
except InvalidPasswordError as e:
    logger.warning("Password has been used recently")
    raise
else:
    logger.info("Password not previously used")
```

## File Utils

Handle files securely:

```python
import logging

from archipy.helpers.utils.file_utils import FileUtils
from archipy.models.errors import InvalidArgumentError, OutOfRangeError

# Configure logging
logger = logging.getLogger(__name__)

# Create a secure link to a file with expiration
try:
    link = FileUtils.create_secure_link("/path/to/document.pdf", minutes=60)
except (InvalidArgumentError, OutOfRangeError) as e:
    logger.error(f"Error creating link: {e}")
    raise
else:
    logger.info(f"Secure link: {link}")

# Validate file name against allowed extensions
try:
    is_valid = FileUtils.validate_file_name("document.pdf")
except InvalidArgumentError as e:
    logger.error(f"Error validating file: {e}")
    raise
else:
    logger.info(f"File is valid: {is_valid}")
```

## Base Utils

Validate and sanitize data:

```python
import logging

from archipy.helpers.utils.base_utils import BaseUtils
from archipy.models.errors import InvalidArgumentError

# Configure logging
logger = logging.getLogger(__name__)

# Sanitize phone number
phone = BaseUtils.sanitize_iranian_landline_or_phone_number("+989123456789")
logger.info(f"Sanitized phone: {phone}")  # 09123456789

# Validate Iranian national code
try:
    BaseUtils.validate_iranian_national_code_pattern("1234567891")
except InvalidArgumentError as e:
    logger.error(f"Invalid national code: {e}")
    raise
else:
    logger.info("National code is valid")
```

## Error Utils

Utilities for standardized error introspection. See the [Error Handling](../error_handling.md) for
comprehensive patterns using ArchiPy's domain-specific exceptions.

## App Utils

FastAPI application utilities:

```python
import logging

from archipy.helpers.utils.app_utils import AppUtils, FastAPIUtils
from archipy.configs.base_config import BaseConfig

# Configure logging
logger = logging.getLogger(__name__)

# Create a FastAPI app with standard config
app = AppUtils.create_fastapi_app(BaseConfig.global_config())

# AppUtils.create_fastapi_app already registers the exception handlers
# (archipy.helpers.errors.fastapi.setup_exception_handlers); pass configure_exception_handlers=False to skip them.


# Set up CORS (reads origins from config.FASTAPI.CORS_MIDDLEWARE_ALLOW_ORIGINS)
FastAPIUtils.setup_cors(app, BaseConfig.global_config())

logger.info("FastAPI app configured successfully")
```

## String Utils

String manipulation utilities. `StringUtils` provides helpers for common string operations. See the
[Utils API Reference](../../api_reference/helpers/utils.md#string-utils) for the full method list.

## Keycloak Utils {#keycloak-utils}

Authentication and authorization utilities with Keycloak integration:

Import `fastapi_auth` and `grpc_auth` from `archipy.adapters.keycloak.auth`. The FastAPI guard is an async dependency.
The gRPC decorator supports synchronous and asynchronous servicer methods.

```python
import logging
from uuid import UUID

import uvicorn
from fastapi import Depends

from archipy.configs.base_config import BaseConfig
from archipy.helpers.utils.app_utils import AppUtils
from archipy.adapters.keycloak.auth import fastapi_auth
from archipy.models.types.language_type import LanguageType

# Configure logging
logger = logging.getLogger(__name__)

# Initialize your app configuration
config = BaseConfig()
BaseConfig.set_global(config)
app = AppUtils.create_fastapi_app()

# Resource-based authorization for users with role and admin access
@app.get("/users/{user_uuid}/info")
def get_user_info(user_uuid: UUID, user: dict = Depends(fastapi_auth(
    resource_type_param="user_uuid",
    resource_type="users",
    required_roles={"user"},
    admin_roles={"superusers", "administrators"},
    lang=LanguageType.EN,
))):
    return {
        "message": f"User info for {user_uuid}",
        "username": user.get("preferred_username")
    }

# The dependency is async, so it works the same for def and async def endpoints
@app.get("/employees/{employee_uuid}/info")
async def get_employee_info(employee_uuid: UUID, employee: dict = Depends(fastapi_auth(
    resource_type_param="employee_uuid",
    resource_type="employees",
    required_roles={"employee", "manager", "user"},
    all_roles_required=False,  # User can have any of these roles
    admin_roles={"hr_admins", "system_admins"},
    lang=LanguageType.FA,
))):
    return {
        "message": f"Employee info for {employee_uuid}",
        "username": employee.get("preferred_username")
    }

uvicorn.run(app, host="0.0.0.0", port=8000)  # noqa: S104
```

`resource_type` and `resource_type_param` go together: setting only one raises `ConfigurationError` when the
dependency is built, instead of silently skipping the ownership check.

`fastapi_auth` returns the UserInfo dict, and it sets `AuthContextManager` for the request, so code below the endpoint
can read the caller without receiving the request:

```python
from archipy.adapters.keycloak.auth import AuthContextManager

def audit_log(action: str) -> None:
    caller = AuthContextManager.get_auth_context()  # AuthenticatedUserDTO, or None outside a guarded request
    logger.info("%s by %s", action, caller.username if caller else "anonymous")
```

The context is visible to `async def` and `def` endpoints, background tasks and streamed responses, and it is cleared
when the request ends.

Read `raw_user_info`, `token_info`, `actor_chain` and `roles` from the auth context.

## See Also

For more examples and detailed documentation:

- [Helpers Overview](../../api_reference/helpers/index.md)
- [Utils API Reference](../../api_reference/helpers/utils.md)
- [Configuration Management](../config_management.md)
- [Keycloak Adapter](../adapters/keycloak.md)

> **Note**: This page contains examples of using ArchiPy's utility functions. For API details, see
> the [Utils API Reference](../../api_reference/helpers/utils.md).

## Authenticated MCP tools

!!! warning "Beta"
    ArchiPy's MCP integration is in beta. The Keycloak verifier and authorization helper may change
    between releases. Pin the version you test and verify tool permissions before upgrading.

Install `uv add "archipy[mcp,keycloak]"`. Create the FastAPI application as usual, then call
`app.mcp()` once per server. FastAPI manages routing and lifespan for stateless Streamable HTTP.
An application that never calls `app.mcp()` has no MCP endpoint.

### Configure authentication and hosts

Set the environment before starting the process. FastAPI and FastMCP read their host settings directly.
Use hostnames without schemes in the allowed host list. Keep proxy Host and Origin headers consistent
with the public URL and FastAPI trusted hosts.

```dotenv
FASTAPI_PUBLIC_URL=https://api.example.org
FASTMCP_HTTP_ALLOWED_HOSTS=["internal.example.org"]
KEYCLOAK__SERVER_URL=https://sso.example.org
KEYCLOAK__REALM_NAME=orders
KEYCLOAK__CLIENT_ID=orders-api
KEYCLOAK__TOKEN_VALIDATION__EXPECTED_AUDIENCE=orders-api
```

### Run multiple MCP servers in one FastAPI app

This example shares a public REST operation with the user server. Only the admin server exposes
the identity tool. Omit the admin registration and its tools to keep that path unavailable.
Replace the example import from `my_service` with your application's order service.

| Path | Operation | Required scopes |
| --- | --- | --- |
| `/mcp/user` | `categories` | `catalog.read` |
| `/mcp/user` | `get_orders` | `orders.read` |
| `/mcp/admin` | `identity` | `identity.read` and `orders.admin` |
| `/catalog/categories` | Public REST GET | None |

```python
from fastmcp.server.auth import require_scopes
from fastmcp.server.middleware import AuthMiddleware

from archipy.adapters.keycloak.auth import get_authenticated_actor_and_owner
from archipy.adapters.keycloak.mcp import KeycloakMCPVerifier, require_tool_auth
from my_service import order_logic
from archipy.configs.base_config import BaseConfig
from archipy.helpers.utils.app_utils import AppUtils

config = BaseConfig()
BaseConfig.set_global(config)
app = AppUtils.create_fastapi_app(config)

users = app.mcp(
    path="/mcp/user",
    auth=KeycloakMCPVerifier(config.KEYCLOAK),
    middleware=[AuthMiddleware(auth=require_tool_auth)],
)
admins = app.mcp(
    path="/mcp/admin",
    auth=KeycloakMCPVerifier(config.KEYCLOAK),
    middleware=[AuthMiddleware(auth=require_tool_auth)],
)


@users.tool(auth=require_scopes("catalog.read"))
@app.get("/catalog/categories")
async def categories() -> list[str]:
    """List public product categories."""
    return ["books", "music"]


@users.tool(auth=require_scopes("orders.read"))
async def get_orders():
    """List orders accessible to the current actor for this owner."""
    actor, owner = get_authenticated_actor_and_owner()
    return await order_logic.get_orders(actor=actor, owner=owner)


@admins.tool(auth=require_scopes("identity.read", "orders.admin"))
async def identity() -> dict[str, str]:
    """Return the acting party and resource owner for this request."""
    actor, owner = get_authenticated_actor_and_owner()
    return {"actor": actor.id, "owner": str(owner.owner_uuid)}
```

FastAPI dependencies, including global guards, do not protect MCP requests. MCP scope checks
likewise do not protect REST routes. Use separate entry points around shared business logic
when a route needs FastAPI dependency injection.

Pass `auth` to each server. The `require_tool_auth` middleware hides and denies tools without
an explicit authorization check. Without this middleware, FastMCP can expose tools without
explicit checks to any authenticated caller. Use `require_scopes` to require every listed scope.
Simply registering a REST route never adds a tool.

Configure Keycloak to issue RS256 bearer access tokens with the API audience, a UUID subject,
an expiry and the required scopes. The verifier reads realm signing keys from the configured server.
Set `KEYCLOAK__TOKEN_VALIDATION__EXPECTED_ISSUER` when the public issuer differs from the internal realm URL.
Use HTTPS in production.

The MCP guard uses signed access-token claims. Include the organization ID in the access token's
organization mapper for organization ownership. Select one organization. Set
`KEYCLOAK__TOKEN_VALIDATION__REQUIRE_ORGANIZATION=true` to require one.
The outermost delegated `act.sub` or `act.client_id` identifies the actor. Delegation preserves the owner.
Check resource-level permissions in the business logic. Keep tokens and arguments out of logs.

### Connect to both servers

Install `uv add "fastmcp-slim[client]"` in the client project. Supply short-lived tokens at runtime.
Give `USER_TOKEN` the `orders.read` scope and `ADMIN_TOKEN` both admin scopes from the table.
Each client discovers only the tools authorized for its token on its own server.

```python
import asyncio
import os

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport


def connect(path: str, token: str) -> Client:
    return Client(StreamableHttpTransport(f"https://api.example.org{path}", auth=token))


async def main() -> None:
    async with (
        connect("/mcp/user", os.environ["USER_TOKEN"]) as users,
        connect("/mcp/admin", os.environ["ADMIN_TOKEN"]) as admins,
    ):
        assert "identity" not in {tool.name for tool in await users.list_tools()}
        assert "get_orders" not in {tool.name for tool in await admins.list_tools()}
        orders = await users.call_tool("get_orders", {})
        identity = await admins.call_tool("identity", {})
        assert not orders.is_error and not identity.is_error


asyncio.run(main())
```
