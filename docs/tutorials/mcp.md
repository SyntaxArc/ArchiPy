---
title: Authenticated MCP tools
description: Share FastAPI handlers across REST and multiple MCP servers with Keycloak scopes and ArchiPy actor and owner context.
---

# Authenticated MCP tools

!!! warning "Beta"
    ArchiPy's MCP integration is in beta. The Keycloak verifier and authorization helper may change
    between releases. Pin the version you test and verify tool permissions before upgrading.

## Install ArchiPy

```bash
uv add "archipy[fastapi,mcp,keycloak]"
```

Call `create_keycloak_mcp(app, config.KEYCLOAK, path)` once per server. It calls `app.mcp()` with the verifier and middleware. FastAPI manages routing and lifespan for stateless Streamable HTTP.
An application that never calls `app.mcp()` has no MCP endpoint.

## Configure authentication and hosts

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

## Run multiple MCP servers in one FastAPI app

Save the server below as `main.py`. One Python function, `categories`, handles three entry points.
A REST request or an MCP call runs the function once. The MCP server calls it directly without
making an HTTP request to the REST route.

| Entry point | Python function | Required scopes |
| --- | --- | --- |
| `GET /catalog/categories` | `categories` | Public |
| `/mcp/user` tool `categories` | `categories` | `catalog.read` |
| `/mcp/admin` tool `list_categories` | `categories` | `catalog.admin` |
| `GET /status` (REST only) | `status` | Public |
| `/mcp/admin` tool `identity` (MCP only) | `identity` | `identity.read` and `orders.admin` |

```python
from fastmcp.server.auth import require_scopes

from archipy.adapters.keycloak.auth import get_authenticated_actor_and_owner
from archipy.adapters.keycloak.mcp import create_keycloak_mcp, mcp_auth
from archipy.configs.base_config import BaseConfig
from archipy.helpers.utils.app_utils import AppUtils

config = BaseConfig()
BaseConfig.set_global(config)
app = AppUtils.create_fastapi_app(config)

users = create_keycloak_mcp(app, config.KEYCLOAK, "/mcp/user")
admins = create_keycloak_mcp(app, config.KEYCLOAK, "/mcp/admin")


@users.tool(auth=require_scopes("catalog.read"))
@app.get("/catalog/categories")
async def categories() -> list[str]:
    """List public product categories."""
    return ["books", "music"]


admins.tool(name="list_categories", auth=require_scopes("catalog.admin"))(categories)


@app.get("/status")
async def status() -> dict[str, bool]:
    """Report whether the app is running."""
    return {"ready": True}


@admins.tool(auth=require_scopes("identity.read", "orders.admin"))
async def identity() -> dict[str, str]:
    """Return the acting party and resource owner for this request."""
    actor, owner = get_authenticated_actor_and_owner()
    return {"actor": actor.id, "owner": str(owner.owner_uuid)}
```

For a local run, export the Keycloak settings above for your realm and use
`FASTAPI_PUBLIC_URL=http://localhost:8000` and `FASTMCP_HTTP_ALLOWED_HOSTS='["localhost"]'`.

```bash
uv run fastapi run main.py --host 127.0.0.1 --port 8000
# In another terminal
curl http://localhost:8000/catalog/categories
curl http://localhost:8000/status
```

Choose which tools to register on each server. Omit the `admins` server and its registrations
to remove the admin path entirely. A path name alone grants no privileges.

## Keep REST and MCP authorization separate

The catalog data is public through REST even though both MCP tools require scopes.
FastAPI dependencies, including global guards, do not protect MCP requests. MCP scope checks
likewise do not protect REST routes. Use separate entry points around shared business logic
when a route needs FastAPI dependency injection.

The helper installs `KeycloakMCPMiddleware`, which hides and denies tools without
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
In an order service, pass both values from `get_authenticated_actor_and_owner()` to
`await order_logic.get_orders(actor=actor, owner=owner)`. Check that the actor may read orders
for that owner before returning any data. Keep tokens and arguments out of logs.

## Add a Keycloak tool policy (beta)

For a private profile tool, add this registration after creating the two servers above.
Grant the caller the OAuth scope `profiles.read`. The OpenID Connect scope `openid` requests identity
information and does not grant access to profiles. A Keycloak UMA permission is a separate resource and scope pair.
Configure Keycloak to include realm roles in `realm_access.roles` and client roles in
`resource_access[CLIENT_ID].roles` in the access token. Enable Authorization Services
for the configured client and grant the `read` scope on the `profiles` resource through a Keycloak policy.

```python
@users.tool(
    auth=[
        require_scopes("profiles.read"),
        mcp_auth(
            resource_type="users",
            resource_type_param="user_uuid",
            required_roles=frozenset({"reader", "support"}),
            required_permissions=(("profiles", "read"),),
            admin_roles=frozenset({"support"}),
            require_organization=True,
        ),
    ],
)
async def profile_owner(user_uuid: str) -> str:
    return user_uuid
```

Only the user server exposes this tool. Discovery checks scopes, roles, organization and UMA permissions.
Invocation repeats those checks and compares the top-level `user_uuid` string with the token subject.
A reader can request their own ID. Support staff can request another user's ID if all other checks pass.
Missing or empty IDs fail even for support staff. For resources such as orders, check the stored owner
in your business logic. An order ID does not identify a user.

For database records, query by record ID, owner type and owner UUID together. Check the actor's delegation
rights before returning or changing a record. Apply the same business rule to REST and gRPC callers.
An administrator role bypasses only the subject comparison inside the guard.

The helper installs `KeycloakMCPMiddleware()` on each server. FastMCP's auth callback alone
does not receive arguments. Without this middleware, resource-protected tools stay hidden and calls fail.
The middleware also denies tools without explicit auth. Existing scope-only tools can keep using
`AuthMiddleware(auth=require_tool_auth)`.

### Policy defaults and token lifetime

With `create_keycloak_mcp`, omit `require_organization` to inherit the Keycloak setting.
Use `True` to require a selection or `False` to permit personal access on one tool.
Scope-only tools inherit the setting. If you pass `KeycloakMCPVerifier` directly to `app.mcp()`,
its organization requirement applies to the whole HTTP request before tool checks.

For a [shared Keycloak policy](adapters/keycloak.md#share-authorization-rules-across-fastapi-grpc-and-mcp),
use `@users.tool(auth=mcp_auth(**policy))`. Keep tool-specific resource arguments on the guard.

Use `mcp_auth(required_scopes=frozenset({"profiles.read"}))` for the same scope policy as
`fastapi_auth` and `grpc_auth`. Native `require_scopes` also supports FastMCP's scope challenges.
Every check in an auth list must pass.

The verifier checks signed JWTs locally. Removing a role or ending a session may leave a previously
issued token usable until it expires. Use short access-token lifetimes. If immediate revocation matters,
check session or token activity against Keycloak before sensitive operations. A nonzero
`REMOTE_CACHE_TTL_SECONDS` can also delay updates to UMA decisions.
Debug logs from `archipy.adapters.keycloak.mcp` report denial categories without token or argument values.

These protections apply to HTTP. FastMCP skips OAuth checks over STDIO. Keep protected tools off STDIO
unless the calling process has an independent authorization boundary.

## Connect to both servers

Install `uv add "fastmcp-slim[client]"` in the client project. Supply short-lived tokens at runtime.
Give `USER_TOKEN` the `catalog.read` scope and `ADMIN_TOKEN` the `catalog.admin`, `identity.read`
and `orders.admin` scopes. Set `API_URL` to your public URL when running against a deployed server.
Each client discovers only the tools authorized for its token on its own server.

```python
import asyncio
import os

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport


def connect(path: str, token: str) -> Client:
    base_url = os.getenv("API_URL", "http://localhost:8000")
    return Client(StreamableHttpTransport(f"{base_url}{path}", auth=token))


async def main() -> None:
    async with (
        connect("/mcp/user", os.environ["USER_TOKEN"]) as users,
        connect("/mcp/admin", os.environ["ADMIN_TOKEN"]) as admins,
    ):
        assert "categories" in {tool.name for tool in await users.list_tools()}
        assert {tool.name for tool in await admins.list_tools()} == {"list_categories", "identity"}
        public_catalog = await users.call_tool("categories", {})
        admin_catalog = await admins.call_tool("list_categories", {})
        assert public_catalog.data == admin_catalog.data == ["books", "music"]
        identity = await admins.call_tool("identity", {})
        assert {"actor", "owner"} <= identity.data.keys()


asyncio.run(main())
```
