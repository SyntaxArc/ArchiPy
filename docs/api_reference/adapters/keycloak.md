---
title: Keycloak
description: API reference for the Keycloak adapter ports and adapters.
---

# Keycloak

The `keycloak` adapter provides integration with Keycloak for identity and access management, including token
validation, user management, and role-based access control.

> **Note:** Import from `ports`, `adapters` and `auth`. The resource and protocol mixins are private.
> The sync and async ports and adapters expose their public methods.

[Keycloak tutorial](../../tutorials/adapters/keycloak.md) · [`KeycloakConfig`](../configs.md#archipy.configs.config_template.KeycloakConfig)

## Ports

Abstract port interface defining the Keycloak adapter contract.

::: archipy.adapters.keycloak.ports
    options:
      show_source: false

## Adapters

Concrete Keycloak adapter wrapping the Keycloak REST API for authentication and authorization operations.

::: archipy.adapters.keycloak.adapters
    options:
      show_source: false

## Auth Guards

FastAPI dependencies and gRPC decorators that authenticate a bearer token against Keycloak and check roles,
permissions and resource ownership. Both guards populate typed organization details from authenticated UserInfo in the auth context.
`require_organization` overrides `KeycloakConfig.TOKEN_VALIDATION.REQUIRE_ORGANIZATION`, which defaults to False.

`resolve_owner(context)` returns an immutable `OwnerDTO` with `owner_uuid` and `OwnerType.USER` or `OwnerType.ORGANIZATION`.
Only the matching `user` (`KeycloakUserInfoDTO`) or `organization` (`KeycloakOrganizationClaimDTO`) field is populated.
`is_user` and `is_organization` are read-only convenience properties and do not appear in JSON output.
`get_authenticated_actor()` returns the current outermost actor, falling back to the authenticated user for direct requests.
It raises `UnauthenticatedError` when no request context exists.
`get_authenticated_actor_and_owner()` combines both helpers and returns `(ActorDTO, OwnerDTO)`, propagating their errors.
`get_authenticated_owner()` delegates using the current request context and raises `UnauthenticatedError` if absent.
Ambiguous organization ownership raises `PermissionDeniedError`; it never falls back to personal ownership.
See [resource ownership](../../tutorials/adapters/keycloak.md#resource-ownership) for the contract and UUID migration notes.

::: archipy.adapters.keycloak.auth
    options:
      show_source: false

## MCP authentication (beta)

Install `archipy[fastapi,mcp,keycloak]` to use `archipy.adapters.keycloak.mcp`. This API is in beta and may change.

Use `create_keycloak_mcp(app, config.KEYCLOAK, "/mcp")` for a FastAPI HTTP server with a Keycloak verifier
and middleware. Each call registers a separate server.
The verifier requires an expected audience and builds the request context from signed access-token claims.
Include the organization ID in the access token when tools use organization ownership.

The middleware requires explicit authorization on tools, resources, resource templates and prompts.
Pass `auth=mcp_auth(...)` to `@server.tool`, `@server.resource` or `@server.prompt`.
[Resource and prompt support](../../tutorials/mcp.md#guard-resources-and-prompts-with-the-same-policy-beta)
requires ArchiPy 6.6.0 or later. Guarded reads return private cache hints with a zero TTL.
Combine it with OAuth scopes using `auth=[require_scopes("openid"), mcp_auth(...)]`. Both checks must pass.

| Option | Behavior |
| --- | --- |
| `**policy` | Unpack a shared `KeycloakGuardPolicyDTO` with `mcp_auth(**policy)`. |
| `required_scopes` | Require all listed OAuth scopes from the signed access token. |
| `required_roles` | Accept any listed realm or configured client role from the signed token. |
| `all_roles_required=True` | Require every listed role. |
| `required_permissions` | Check every (resource, scope) pair with Keycloak UMA using the verifier's client and authorization cache settings. |
| `resource_type`, `resource_type_param` | Set both together. The named tool argument, prompt argument or URI template parameter must equal the subject at invocation. |
| `admin_roles` | Allow any listed role to bypass only the subject comparison. |
| `require_organization` | The helper inherits the configured default. True requires selection and False allows personal access. A directly installed verifier still enforces its HTTP policy. |
| `lang` | Select the language for ArchiPy errors. FastMCP hides denied components and returns generic failures. |

See [Authenticated MCP tools](../../tutorials/mcp.md) for independent user and admin endpoints.
