"""Keycloak access token verification for the optional FastMCP transport."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cached_property
from types import MappingProxyType
from typing import TYPE_CHECKING, override

from fastmcp.prompts.base import Prompt
from fastmcp.resources.base import Resource
from fastmcp.resources.template import ResourceTemplate
from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.server.dependencies import get_context
from fastmcp.server.middleware import AuthMiddleware
from fastmcp.server.transforms import Namespace
from fastmcp.tools.base import Tool
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from pydantic import ValidationError
from starlette.middleware import Middleware
from starlette.responses import Response

from archipy.adapters.keycloak.adapters import AsyncKeycloakAdapter
from archipy.adapters.keycloak.auth import (
    DEFAULT_LANG,
    AuthContextManager,
    _build_auth_context,
    _check_permissions_async,
    _check_resource_access,
    _check_roles,
    _check_scopes,
    _extract_roles,
)
from archipy.models.dtos.keycloak.auth_dtos import KeycloakGuardPolicyDTO
from archipy.models.dtos.keycloak.token_dtos import KeycloakTokenClaimsDTO, KeycloakUserInfoDTO
from archipy.models.errors import BaseError, ConfigurationError, PermissionDeniedError, UnauthenticatedError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator, Mapping, Sequence

    import mcp_types as mt
    from fastapi import FastAPI
    from fastmcp import FastMCP
    from fastmcp.prompts.base import PromptResult
    from fastmcp.resources.base import ResourceResult
    from fastmcp.server.auth import AccessToken, AuthContext
    from fastmcp.server.middleware import CallNext, MiddlewareContext
    from fastmcp.tools.base import ToolResult
    from starlette.types import ASGIApp, Receive, Scope, Send

    from archipy.configs.sections.keycloak import KeycloakConfig
    from archipy.models.types.language_type import LanguageType


logger = logging.getLogger(__name__)


def _deny(reason: str) -> bool:
    """Keep arguments, claims, tokens and provider responses out of diagnostics."""
    logger.debug("MCP authorization denied: %s", reason)
    return False


def require_tool_auth(context: AuthContext) -> bool:
    """Hide and deny tools without an explicit FastMCP authorization check."""
    return context.token is not None and context.tool is not None and bool(context.tool.auth)


class KeycloakMCPVerifier(JWTVerifier):
    """Verify Keycloak RS256 access tokens against the configured realm's signing keys."""

    def __init__(self, config: KeycloakConfig) -> None:
        """Require a dedicated audience and allow a separate public issuer for proxied realms."""
        validation = config.TOKEN_VALIDATION
        self._config = config.model_copy(deep=True)
        self._require_organization = validation.REQUIRE_ORGANIZATION
        if not config.SERVER_URL or not config.REALM_NAME or not validation.EXPECTED_AUDIENCE:
            raise ConfigurationError(operation="mcp", reason="Configure Keycloak server, realm and expected audience")
        realm = f"{config.SERVER_URL.rstrip('/')}/realms/{config.REALM_NAME}"
        super().__init__(
            jwks_uri=f"{realm}/protocol/openid-connect/certs",
            issuer=validation.EXPECTED_ISSUER or realm,
            audience=validation.EXPECTED_AUDIENCE,
            algorithm="RS256",
        )

    @override
    async def load_access_token(self, token: str) -> AccessToken | None:
        """Reject tokens without an expiry and non-access tokens after signature validation."""
        access = await super().load_access_token(token)
        if access is None or access.expires_at is None or access.claims.get("typ") != "Bearer":
            return None
        return access

    @override
    def get_middleware(self) -> list[Middleware]:
        """Install the ArchiPy caller context after FastMCP authenticates the bearer."""
        return [
            *super().get_middleware(),
            Middleware(_KeycloakContext, config=self._config, require_organization=self._require_organization),
        ]


class _KeycloakContext:
    """Bind verified access-token claims for the lifetime of one stateless MCP request."""

    def __init__(self, app: ASGIApp, config: KeycloakConfig, *, require_organization: bool) -> None:
        self.app = app
        self.config = config
        self.require_organization = require_organization

    @cached_property
    def adapter(self) -> AsyncKeycloakAdapter:
        """Create a realm-specific adapter only when a tool needs UMA."""
        return AsyncKeycloakAdapter(self.config)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        user = scope.get("user")
        if not isinstance(user, AuthenticatedUser):
            await self.app(scope, receive, send)
            return
        access = user.access_token
        try:
            info = KeycloakUserInfoDTO.model_validate(access.claims)
            context = _build_auth_context(
                info,
                access.token,
                _extract_roles(info, self.config.CLIENT_ID),
                KeycloakTokenClaimsDTO.model_validate(access.claims),
                require_organization=self.require_organization,
            )
        except ValidationError, PermissionDeniedError, UnauthenticatedError:
            await Response(status_code=403)(scope, receive, send)
            return
        source = _source.set(self)
        marker = AuthContextManager.set_auth_context(context)
        try:
            await self.app(scope, receive, send)
        finally:
            _source.reset(source)
            AuthContextManager.clear_auth_context(marker)


_source: ContextVar[_KeycloakContext | None] = ContextVar("mcp_keycloak_source", default=None)
_arguments: ContextVar[Mapping[str, object] | str | None] = ContextVar("mcp_arguments", default=MappingProxyType({}))


@contextmanager
def _bind_arguments(value: Mapping[str, object] | str | None) -> Generator[None]:
    """Only discovery uses None. Nested calls restore the outer request on exit."""
    marker = _arguments.set(value)
    try:
        yield
    finally:
        _arguments.reset(marker)


async def _target(context: AuthContext, arguments: Mapping[str, object] | str, name: str) -> object:
    """Use FastMCP's own URI parser for the resolved template."""
    if isinstance(arguments, str):
        if not isinstance(context.component, ResourceTemplate):
            return None
        template = context.component
        values = template.matches(arguments)
        if values is None:
            # Providers can check the original template before FastMCP checks its public URI.
            for transform in get_context().fastmcp.transforms:
                if isinstance(transform, Namespace):
                    (template,) = await transform.list_resource_templates([template])
            values = template.matches(arguments)
        return (values or {}).get(name)
    return arguments.get(name)


class _ComponentPolicy:
    """Apply shared guard settings to a FastMCP component and its request arguments."""

    def __init__(
        self,
        policy: KeycloakGuardPolicyDTO,
        resource_type: str | None,
        resource_type_param: str | None,
        lang: LanguageType,
    ) -> None:
        """Bind immutable requirements to the component's resource argument."""
        self.policy = policy
        self.resource_type = resource_type
        self.resource_type_param = resource_type_param
        self.lang = lang

    async def __call__(self, context: AuthContext) -> bool:
        policy = self.policy
        source = _source.get()
        caller = AuthContextManager.get_auth_context()
        if source is None or caller is None or context.token is None:
            return _deny("missing verified context")
        if caller.token.get_secret_value() != context.token.token:
            return _deny("token mismatch")
        if policy.require_organization and caller.selected_organization is None:
            return _deny("organization required by component")
        roles = set(caller.roles)
        arguments = _arguments.get()
        try:
            _check_scopes(caller.token_info, policy.required_scopes, self.lang)
            _check_roles(roles, policy.required_roles, policy.all_roles_required, self.lang)
            if self.resource_type_param and arguments is not None:
                target = await _target(context, arguments, self.resource_type_param)
                if not isinstance(target, str) or not target.strip():
                    return _deny("missing resource identifier")
                _check_resource_access(
                    caller.raw_user_info,
                    target,
                    roles,
                    policy.admin_roles,
                    self.lang,
                    self.resource_type,
                )
            if policy.required_permissions:
                await _check_permissions_async(
                    source.adapter,
                    context.token.token,
                    policy.required_permissions,
                    self.lang,
                )
        except BaseError as error:
            return _deny(type(error).__name__)
        return True


def create_keycloak_mcp(app: FastAPI, config: KeycloakConfig, path: str = "/mcp") -> FastMCP:
    """Register a guarded HTTP server with organization selection evaluated per component."""
    settings = config.model_copy(deep=True)
    required = settings.TOKEN_VALIDATION.REQUIRE_ORGANIZATION
    settings.TOKEN_VALIDATION.REQUIRE_ORGANIZATION = False
    return app.mcp(
        path,
        auth=KeycloakMCPVerifier(settings),
        middleware=[KeycloakMCPMiddleware(require_organization=required)],
    )


class KeycloakMCPMiddleware(AuthMiddleware):
    """Require explicit component auth and bind request parameters for ownership checks."""

    def __init__(self, *, require_organization: bool = False) -> None:
        """Deny unguarded components and apply the configured organization default."""
        self.require_organization = require_organization
        super().__init__(auth=self._allows_component)

    def _allows_component(self, context: AuthContext) -> bool:
        component = context.component
        caller = AuthContextManager.get_auth_context()
        if (
            context.token is None
            or caller is None
            or not isinstance(component, (Tool, Prompt, Resource, ResourceTemplate))
            or not component.auth
        ):
            return _deny("missing caller or component policy")
        if not self.require_organization or caller.selected_organization is not None:
            return True
        checks = component.auth if isinstance(component.auth, list) else [component.auth]
        if any(isinstance(check, _ComponentPolicy) and check.policy.require_organization is False for check in checks):
            return True
        return _deny("organization required by server")

    @override
    async def on_list_tools(
        self,
        context: MiddlewareContext[mt.ListToolsRequest],
        call_next: CallNext[mt.ListToolsRequest, Sequence[Tool]],
    ) -> Sequence[Tool]:
        """Defer target checks during discovery."""
        with _bind_arguments(None):
            return await super().on_list_tools(context, call_next)

    @override
    async def on_list_resources(
        self,
        context: MiddlewareContext[mt.ListResourcesRequest],
        call_next: CallNext[mt.ListResourcesRequest, Sequence[Resource]],
    ) -> Sequence[Resource]:
        """Defer target checks during discovery."""
        with _bind_arguments(None):
            return await super().on_list_resources(context, call_next)

    @override
    async def on_list_resource_templates(
        self,
        context: MiddlewareContext[mt.ListResourceTemplatesRequest],
        call_next: CallNext[mt.ListResourceTemplatesRequest, Sequence[ResourceTemplate]],
    ) -> Sequence[ResourceTemplate]:
        """Defer target checks during discovery."""
        with _bind_arguments(None):
            return await super().on_list_resource_templates(context, call_next)

    @override
    async def on_list_prompts(
        self,
        context: MiddlewareContext[mt.ListPromptsRequest],
        call_next: CallNext[mt.ListPromptsRequest, Sequence[Prompt]],
    ) -> Sequence[Prompt]:
        """Defer target checks during discovery."""
        with _bind_arguments(None):
            return await super().on_list_prompts(context, call_next)

    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        """Bind the request before FastMCP evaluates component policies."""
        with _bind_arguments(context.message.arguments or {}):
            return await super().on_call_tool(context, call_next)

    @override
    async def on_get_prompt(
        self,
        context: MiddlewareContext[mt.GetPromptRequestParams],
        call_next: CallNext[mt.GetPromptRequestParams, PromptResult],
    ) -> PromptResult:
        """Bind the request before FastMCP evaluates component policies."""
        with _bind_arguments(context.message.arguments or {}):
            return await super().on_get_prompt(context, call_next)

    @override
    async def on_read_resource(
        self,
        context: MiddlewareContext[mt.ReadResourceRequestParams],
        call_next: CallNext[mt.ReadResourceRequestParams, ResourceResult],
    ) -> ResourceResult:
        """Bind the request before FastMCP evaluates component policies."""
        with _bind_arguments(str(context.message.uri)):
            result = await super().on_read_resource(context, call_next)
            return result.model_copy(update={"cache_scope": "private", "ttl_ms": 0})


def mcp_auth(  # noqa: PLR0913, PLR0917 - match fastapi_auth and grpc_auth options
    resource_type_param: str | None = None,
    resource_type: str | None = None,
    required_roles: frozenset[str] | None = None,
    all_roles_required: bool = False,
    required_permissions: tuple[tuple[str, str], ...] | None = None,
    admin_roles: frozenset[str] | None = None,
    lang: LanguageType = DEFAULT_LANG,
    *,
    require_organization: bool | None = None,
    required_scopes: frozenset[str] | None = None,
) -> Callable[[AuthContext], Awaitable[bool]]:
    """Authorize a FastMCP component using verified claims and optional Keycloak UMA permissions.

    Install KeycloakMCPMiddleware for resource checks. Admin roles bypass ownership only.
    Unpack a shared KeycloakGuardPolicyDTO with **policy.
    Use create_keycloak_mcp for per-component organization overrides.
    """
    if (resource_type is not None or resource_type_param is not None) and (
        not resource_type or not resource_type.strip() or not resource_type_param or not resource_type_param.strip()
    ):
        raise ConfigurationError(
            operation="mcp_auth",
            reason="resource_type and resource_type_param must be set together",
            lang=lang,
        )

    policy = KeycloakGuardPolicyDTO(
        required_scopes=required_scopes,
        required_roles=required_roles,
        all_roles_required=all_roles_required,
        required_permissions=required_permissions,
        admin_roles=admin_roles,
        require_organization=require_organization,
    )

    return _ComponentPolicy(policy, resource_type, resource_type_param, lang)
