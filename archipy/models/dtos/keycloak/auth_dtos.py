"""Keycloak-related data transfer objects."""

from typing import Any
from uuid import UUID

from pydantic import ConfigDict, Field, SecretStr

from archipy.models.dtos.base_dtos import BaseDTO
from archipy.models.dtos.keycloak.token_dtos import (
    KeycloakOrganizationClaimDTO,
    KeycloakTokenClaimsDTO,
    KeycloakUserInfoDTO,
)
from archipy.models.types.actor_type import ActorType


class KeycloakGuardPolicyDTO(BaseDTO):
    """Access requirements shared by REST, gRPC and MCP guards.

    Scope and role names are exact identifiers. A missing organization override
    inherits the server default. Unpack with ``**policy`` on any guard.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    required_scopes: frozenset[str] | None = None
    required_roles: frozenset[str] | None = None
    all_roles_required: bool = False
    required_permissions: tuple[tuple[str, str], ...] | None = None
    admin_roles: frozenset[str] | None = None
    require_organization: bool | None = None

    def keys(self) -> tuple[str, ...]:
        """Expose only declared policy fields for Python keyword unpacking."""
        return tuple(type(self).model_fields)

    def __getitem__(self, key: str) -> Any:  # noqa: ANN401 - heterogeneous keyword values for **policy
        """Return the validated value without converting nested types."""
        if key not in type(self).model_fields:
            raise KeyError(key)
        return getattr(self, key)


class ActorDTO(BaseDTO):
    """One actor from an RFC 8693 ``act`` claim (impersonator or delegated client)."""

    id: str
    type: ActorType


class AuthenticatedUserDTO(BaseDTO):
    """Authenticated caller, including UserInfo organizations and the selected organization.

    ``organizations`` preserves UserInfo organization details keyed by alias.
    ``selected_organization`` is None for personal or ``organization:*`` contexts.
    ``user_uuid`` parses the authenticated subject as a UUID; JSON output remains a string.
    """

    user_uuid: UUID
    username: str
    email: str
    roles: list[str]
    token: SecretStr
    raw_user_info: KeycloakUserInfoDTO
    actor_chain: list[ActorDTO] = Field(default_factory=list)
    token_info: KeycloakTokenClaimsDTO = Field(default_factory=KeycloakTokenClaimsDTO)
    organizations: dict[str, KeycloakOrganizationClaimDTO] = Field(default_factory=dict)
    selected_organization: KeycloakOrganizationClaimDTO | None = None

    @property
    def is_impersonated(self) -> bool:
        """True when the token was issued on behalf of the user by another actor."""
        return bool(self.actor_chain)

    @property
    def current_actor(self) -> ActorDTO | None:
        """The current acting party (outermost ``act``: admin or delegated client), if any.

        Earlier actors in a delegation chain are available via :attr:`actor_chain`.
        """
        return self.actor_chain[0] if self.actor_chain else None

    def propagation_headers(self) -> dict[str, str]:
        """Headers for calling downstream services on behalf of the same subject.

        The bearer token itself carries the ``act`` claim, so downstream services
        that validate it see the same impersonation data. No separate impersonation
        header is emitted because it could be spoofed.
        """
        return {"Authorization": f"Bearer {self.token.get_secret_value()}"}
