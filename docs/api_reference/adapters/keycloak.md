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

Install `archipy[mcp,keycloak]` to use `archipy.adapters.keycloak.mcp`. This API is in beta and may change.

Pass `KeycloakMCPVerifier(config.KEYCLOAK)` as the `auth` argument to each `app.mcp()` call.
The verifier requires an expected audience and builds the request context from signed access-token claims.
Include the organization ID in the access token when tools use organization ownership.

Add `AuthMiddleware(auth=require_tool_auth)` to each server to hide and deny tools that lack an explicit
authorization check. See [Authenticated MCP tools](../../tutorials/helpers/utils.md#authenticated-mcp-tools)
for independent user and admin endpoints.
