---
title: Authenticated MCP tools
description: Share FastAPI handlers across REST and multiple MCP servers with Keycloak scopes and ArchiPy actor and owner context.
---

# Authenticated MCP tools

!!! warning "Beta"
    ArchiPy's MCP integration is in beta. The Keycloak verifier and authorization helper may change
    between releases. Pin the version you test and verify tool permissions before upgrading.

Build one FastAPI app with a public catalog and two Model Context Protocol (MCP) endpoints.
You'll register the same Python function three times, then use two tokens to test which tools
each caller can discover and run.

| Caller | `GET /catalog/categories` | `/mcp/user` | `/mcp/admin` |
| --- | --- | --- | --- |
| No token | Public catalog | Authentication required | Authentication required |
| User token | Public catalog | `categories` | No tools |
| Admin token | Public catalog | No tools | `list_categories`, `identity` |

This table assumes the [test scopes below](#configure-authentication-and-hosts). The name
`admin` has no special meaning. To give admins access to both servers, also grant them
`catalog.read`. To keep a tool off a server entirely, omit its registration on that server.

## Install ArchiPy

Use Python 3.14 or later and ArchiPy 6.5.0 or later for `create_keycloak_mcp` and `mcp_auth`.

```bash
uv add "archipy[fastapi,mcp,keycloak]"
```

## Configure authentication and hosts

For a reproducible test, use a development realm called `orders` and an API audience called
`orders-api`. The two calling clients below represent different permissions. They can use the
same realm and audience.

1. Create a client scope for each name in the table. Enable **Include in token scope** for each.
2. Assign the listed scopes as default client scopes to the corresponding test client.
   For optional scopes, request them explicitly during login.
3. Add an audience mapper to both clients so their access tokens include `orders-api` in `aud`.
4. Sign in through each client and obtain a fresh **access token** after applying the changes.
   Keep the two tokens separate. The basic example assumes no organization selection or organization scopes.

| Test client | Access token variable | Application scopes in the `scope` claim |
| --- | --- | --- |
| Catalog reader | `USER_TOKEN` | `catalog.read` |
| Catalog administrator | `ADMIN_TOKEN` | `catalog.admin identity.read orders.admin` |

!!! warning "Restrict who can obtain admin scopes"
    Default scopes apply to every token issued through that client. Use restricted test clients.
    In production, enforce eligibility in Keycloak and add role or permission checks for sensitive tools.

Use short-lived RS256 access tokens with a UUID subject (`sub`), expiry (`exp`) and `typ=Bearer`.
The OpenID Connect scope `openid` requests identity information. It grants no catalog permissions.

In the server terminal, replace the example Keycloak values with your own. The server URL is the
base URL before `/realms/orders`. ArchiPy fetches the realm's public signing keys from that URL.

```bash
export FASTAPI_PUBLIC_URL=http://localhost:8000
export FASTMCP_HTTP_ALLOWED_HOSTS='["localhost"]'
export KEYCLOAK__SERVER_URL=https://sso.example.org
export KEYCLOAK__REALM_NAME=orders
export KEYCLOAK__CLIENT_ID=orders-api
export KEYCLOAK__TOKEN_VALIDATION__EXPECTED_AUDIENCE=orders-api
```

## Run multiple MCP servers in one FastAPI app

Call `create_keycloak_mcp` once per path. Each call registers a native FastAPI `app.mcp()`
server with Keycloak verification and tool authorization. FastAPI manages the lifespan of both
stateless Streamable HTTP servers. Register only the tools you want on each server.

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
from archipy.adapters.keycloak.mcp import create_keycloak_mcp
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
    return {
        "actor": actor.id,
        "actor_type": actor.type.value,
        "owner": str(owner.owner_uuid),
        "owner_type": owner.type.value,
    }
```

## Start the app and check REST

```bash
uv run fastapi run main.py --host 127.0.0.1 --port 8000
```

In another terminal, check the two public routes. Neither request needs a token.

```bash
curl -fsS http://localhost:8000/status              # {"ready":true}
curl -fsS http://localhost:8000/catalog/categories  # ["books","music"]
```

## Connect to both servers

In a separate client project, load both tokens into the current Bash session. The prompts
hide input and keep token values out of shell history.

```bash
uv add "fastmcp-slim[client]"
read -rsp "User access token: " USER_TOKEN && echo
read -rsp "Admin access token: " ADMIN_TOKEN && echo
export USER_TOKEN ADMIN_TOKEN
```

Save the following as `client.py`. The first check deliberately calls a hidden tool by name.
This verifies that the server denies the call even when the caller already knows the tool name.

```python
import asyncio
import os

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport


def connect(path: str, token: str) -> Client:
    base_url = os.getenv("API_URL", "http://localhost:8000")
    return Client(StreamableHttpTransport(f"{base_url}{path}", auth=token))


async def main() -> None:
    async with connect("/mcp/admin", os.environ["USER_TOKEN"]) as restricted:
        assert not await restricted.list_tools()
        denied = await restricted.call_tool("list_categories", {}, raise_on_error=False)
        assert denied.is_error

    async with connect("/mcp/user", os.environ["ADMIN_TOKEN"]) as admin_on_user_path:
        assert not await admin_on_user_path.list_tools()

    async with (
        connect("/mcp/user", os.environ["USER_TOKEN"]) as users,
        connect("/mcp/admin", os.environ["ADMIN_TOKEN"]) as admins,
    ):
        assert {tool.name for tool in await users.list_tools()} == {"categories"}
        assert {tool.name for tool in await admins.list_tools()} == {"list_categories", "identity"}
        public_catalog = await users.call_tool("categories", {})
        admin_catalog = await admins.call_tool("list_categories", {})
        assert public_catalog.data == admin_catalog.data == ["books", "music"]
        identity = await admins.call_tool("identity", {})
        assert identity.data["actor_type"] == identity.data["owner_type"] == "USER"
        assert identity.data["actor"] == identity.data["owner"]


asyncio.run(main())
```

Run `uv run python client.py`. Success is silent. The assertions expect two direct,
personal identities with exactly the application scopes above. The intentional denial may appear
in the server logs. Run `unset USER_TOKEN ADMIN_TOKEN` when finished.

To try a different policy, grant the admin client `catalog.read` and obtain a new token.
Replace the `admin_on_user_path` assertion with
`assert "categories" in {tool.name for tool in await admin_on_user_path.list_tools()}`.
The server code stays the same.

## Keep REST and MCP authorization separate

The catalog data is public through REST even though both MCP tools require scopes.
FastAPI dependencies, including global guards, do not protect MCP requests. MCP scope checks
likewise do not protect REST routes. Use separate entry points around shared business logic
when a route needs FastAPI dependency injection.

### Choose a guard

The `auth=` argument takes a callable. FastMCP evaluates it when listing tools and again
when calling one. With `create_keycloak_mcp`, a tool without an explicit guard stays hidden
and calls fail.

| Requirement | Registration |
| --- | --- |
| Every listed OAuth scope, with FastMCP scope challenges | `@users.tool(auth=require_scopes("catalog.read", "prices.read"))` |
| A Keycloak role | `@users.tool(auth=mcp_auth(required_roles=frozenset({"reader"})))` |
| Reuse one policy across REST, gRPC and MCP | `@users.tool(auth=mcp_auth(**profile_policy))` |

Import `mcp_auth` from `archipy.adapters.keycloak.mcp`. The [profile example](#add-a-keycloak-tool-policy-beta)
defines `profile_policy`. When you supply a list of guards, every guard must pass.

## Identify the actor and owner

The **actor** performs the action. The **owner** determines whose records the action can affect.
The token subject (`sub`) remains the user on whose behalf a delegated call runs.
Use the outermost signed `act` claim for delegation. Never accept actor or owner IDs from tool
arguments as proof of identity.

| Request | `actor_type` and `actor` | `owner_type` and `owner` |
| --- | --- | --- |
| Personal, direct | `USER` · `sub` | `USER` · `sub` |
| Personal, delegated user | `USER` · `act.sub` | `USER` · `sub` |
| Personal, delegated client | `CLIENT` · `act.client_id` | `USER` · `sub` |
| Organization, direct | `USER` · `sub` | `ORGANIZATION` · selected UUID |
| Organization, delegated user | `USER` · `act.sub` | `ORGANIZATION` · selected UUID |
| Organization, delegated client | `CLIENT` · `act.client_id` | `ORGANIZATION` · selected UUID |

For organization access, configure the Keycloak organization mapper to include the organization ID
in the access token and select exactly one organization. The scope `organization:*` requests memberships
without selecting an owner. If organization claims or scopes are present without a valid selection,
owner resolution fails instead of falling back to personal records.

For an order lookup, pass both DTOs to `await order_logic.get_orders(actor=actor, owner=owner)`.
Check delegation rights in the logic layer and filter records by owner type and UUID.
When testing delegation or organization selection, adapt the final two client assertions using the table.

## Add a Keycloak tool policy (beta)

For a private profile tool, add this registration after creating the two servers above.
This optional example combines an OAuth scope, a role, a selected organization and a
Keycloak Authorization Services (UMA) permission. Grant `profiles.read` in the token and
select one organization as described above. A UMA permission is a separate resource and scope pair.
Configure Keycloak to include realm roles in `realm_access.roles` and client roles in
`resource_access[CLIENT_ID].roles` in the access token. Enable Authorization Services
for the configured API client, then set up the permission independently of the tool roles.

1. Create a resource named `profiles` with the authorization scope `read`.
2. Create a realm role named `profile-access` and a role policy requiring it.
3. Create a scope permission linking `profiles`, `read` and that policy.
4. Give the test user either `reader` or `support`. Add `profile-access` for the allowed cases.
   For the denial case, remove only `profile-access` and obtain a fresh token.

The guard checks `profiles.read` in the token. Keycloak evaluates the separate `profiles` and
`read` permission. This lets you verify that `support` alone cannot grant access.

```python
from archipy.adapters.keycloak.mcp import mcp_auth
from archipy.models.dtos.keycloak import KeycloakGuardPolicyDTO

profile_policy = KeycloakGuardPolicyDTO(
    required_scopes=frozenset({"profiles.read"}),
    required_roles=frozenset({"reader", "support"}),
    required_permissions=(("profiles", "read"),),
    admin_roles=frozenset({"support"}),
    require_organization=True,
)


@users.tool(auth=mcp_auth(**profile_policy, resource_type="users", resource_type_param="user_uuid"))
async def profile_owner(user_uuid: str) -> str:
    return user_uuid
```

### Verify the policy

Use a separate profile token for these checks. All rows assume `profiles.read`, a selected
organization and the UMA permission unless stated otherwise. The tool echoes an authorized ID
so you can test the guard without a database.

| Caller | Visible in `list_tools()` | Result of calling `profile_owner` |
| --- | --- | --- |
| Reader passing their own `sub` | Yes | Returns that ID |
| Reader passing another user's ID | Yes | Denied |
| Support passing another user's ID | Yes | Returns the requested ID |
| Support passing an empty ID | Yes | Denied |
| Support without the UMA permission | No | Denied |

Discovery has no tool arguments. During invocation, `KeycloakMCPMiddleware` makes the top-level
`user_uuid` argument available for comparison with `sub`. The `support` role bypasses only that
comparison. Either listed role satisfies `required_roles` by default. Set `all_roles_required=True`
to require both. For an order ID, look up the stored owner in your logic layer.

### Share or override a policy

With `create_keycloak_mcp`, omit `require_organization` to inherit the Keycloak setting.
Use `True` to require a selection or `False` to permit personal access on one tool.
Scope-only tools inherit the setting. If you pass `KeycloakMCPVerifier` directly to `app.mcp()`,
its organization requirement applies to the whole HTTP request before tool checks.

Reuse [the same policy across FastAPI, gRPC and MCP](adapters/keycloak.md#share-authorization-rules-across-fastapi-grpc-and-mcp)
with `fastapi_auth(**profile_policy)` and `grpc_auth(**profile_policy)`. Supply each transport's
resource parameters separately.

## Guard resources and prompts with the same policy (beta)

This section requires ArchiPy 6.6.0 or later. Use the guarded HTTP server
`users` and the `profile_policy` defined above. A fixed resource describes the current caller.
A URI template reads a specific profile. A prompt returns instructions for the client to use.

```python
from fastmcp import Context
from fastmcp.dependencies import CurrentContext

profile_guard = mcp_auth(**profile_policy, resource_type="users", resource_type_param="user_uuid")


@users.resource("identity://self/info", auth=mcp_auth(**profile_policy))
async def current_identity(ctx: Context = CurrentContext()) -> dict[str, str]:
    """Describe the verified actor and effective owner."""
    await ctx.debug("Reading current identity")
    actor, owner = get_authenticated_actor_and_owner()
    return {"actor": actor.id, "owner": str(owner.owner_uuid)}


@users.resource("profiles://users/{user_uuid}", auth=profile_guard)
async def profile_resource(user_uuid: str) -> str:
    """Return the authorized profile identifier."""
    return user_uuid


@users.prompt(auth=profile_guard)
async def profile_prompt(user_uuid: str) -> str:
    """Prepare a summary request for the authorized profile."""
    return f"Summarize the profile at profiles://users/{user_uuid}."
```

With a connected FastMCP `client` and your token's subject in `user_uuid`, run these checks.

```python
await client.list_resources()
await client.list_resource_templates()
await client.list_prompts()
identity = await client.read_resource("identity://self/info")
profile = await client.read_resource(f"profiles://users/{user_uuid}")
prompt = await client.get_prompt("profile_prompt", {"user_uuid": user_uuid})
```

Repeat with another user's ID. A reader can discover the template and prompt but cannot use
either for that ID. Support still needs UMA access. The prompt does not grant resource access.
A fixed URI has no target parameter, so use the verified owner to filter stored records.

FastMCP injects [CurrentContext](https://gofastmcp.com/docs/servers/context) for request operations.
Read identity from ArchiPy inside each handler. Never persist tokens or caller identity in session state.
Guarded resource results request private caching with zero freshness. Disable shared application caches
for caller-specific data. Client cache hints cannot prevent a client from saving content.

[Transforms](https://gofastmcp.com/docs/servers/transforms/transforms) can change the names and
parameters clients see. Keep authorization on the original component. Generated tools without an
explicit policy are denied. Test discovery and direct calls after applying any transform.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| REST works but MCP rejects the host | Match the public URL, proxy Host and Origin headers, and FastAPI trusted hosts. Use hostnames without schemes in the FastMCP allowlist. |
| Both servers reject a token | Check expiry, `typ`, audience and issuer. If the public issuer differs from the internal realm URL, set `KEYCLOAK__TOKEN_VALIDATION__EXPECTED_ISSUER` to the exact `iss` claim. |
| A tool is missing from discovery | Check the path, explicit `auth` check and exact scope names. The admin `identity` tool requires both scopes. |
| A visible profile tool denies a call | Pass a nonempty `user_uuid` matching the token subject unless the caller has the support role. |

## Deploy over HTTPS

Set `FASTAPI_PUBLIC_URL` on the server and `API_URL` on the client to the public HTTPS origin,
for example `https://api.example.org`. Keep the path in each registration. Restrict allowed
hosts to the hostnames used by your deployment and forward the original Host and Origin headers.

The verifier checks signed JWTs locally. Removing a role or ending a session may leave a previously
issued token usable until it expires. Use short access-token lifetimes. If immediate revocation matters,
check session or token activity against Keycloak before sensitive operations. A nonzero
`REMOTE_CACHE_TTL_SECONDS` can also delay updates to UMA decisions.
Debug logs from `archipy.adapters.keycloak.mcp` report denial categories without token or argument values.

These protections apply to HTTP. FastMCP skips OAuth checks over STDIO. Keep protected tools off STDIO
unless the calling process has an independent authorization boundary.
