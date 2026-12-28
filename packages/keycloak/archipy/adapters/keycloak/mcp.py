"""Keycloak access token verification for the optional FastMCP transport."""

from __future__ import annotations

from typing import TYPE_CHECKING, override

from fastmcp.server.auth.providers.jwt import JWTVerifier
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from pydantic import ValidationError
from starlette.middleware import Middleware
from starlette.responses import Response

from archipy.adapters.keycloak.auth import AuthContextManager, _build_auth_context, _extract_roles
from archipy.models.dtos.keycloak.token_dtos import KeycloakTokenClaimsDTO, KeycloakUserInfoDTO
from archipy.models.errors import ConfigurationError, PermissionDeniedError, UnauthenticatedError

if TYPE_CHECKING:
    from fastmcp.server.auth import AccessToken, AuthContext
    from starlette.types import ASGIApp, Receive, Scope, Send

    from archipy.configs.sections.keycloak import KeycloakConfig


def require_tool_auth(context: AuthContext) -> bool:
    """Hide and deny tools without an explicit FastMCP authorization check."""
    return context.token is not None and context.tool is not None and bool(context.tool.auth)


class KeycloakMCPVerifier(JWTVerifier):
    """Verify Keycloak RS256 access tokens against the configured realm's signing keys."""

    def __init__(self, config: KeycloakConfig) -> None:
        """Require a dedicated audience and allow a separate public issuer for proxied realms."""
        validation = config.TOKEN_VALIDATION
        self._client_id = config.CLIENT_ID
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
            Middleware(_KeycloakContext, client_id=self._client_id, require_organization=self._require_organization),
        ]


class _KeycloakContext:
    """Bind verified access-token claims for the lifetime of one stateless MCP request."""

    def __init__(self, app: ASGIApp, client_id: str | None, *, require_organization: bool) -> None:
        self.app = app
        self.client_id = client_id
        self.require_organization = require_organization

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
                _extract_roles(info, self.client_id),
                KeycloakTokenClaimsDTO.model_validate(access.claims),
                require_organization=self.require_organization,
            )
        except ValidationError, PermissionDeniedError, UnauthenticatedError:
            await Response(status_code=403)(scope, receive, send)
            return
        marker = AuthContextManager.set_auth_context(context)
        try:
            await self.app(scope, receive, send)
        finally:
            AuthContextManager.clear_auth_context(marker)
