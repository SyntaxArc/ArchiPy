"""Keycloak authentication and authorization guards for FastAPI and gRPC."""

from __future__ import annotations

import functools
import hashlib
import inspect
import logging
import threading
import time
from contextvars import ContextVar, Token
from functools import cache
from typing import TYPE_CHECKING, Any, NoReturn
from uuid import UUID

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping

from fastapi import Depends, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from archipy.adapters.keycloak.adapters import AsyncKeycloakAdapter, KeycloakAdapter
from archipy.models.dtos.keycloak.auth_dtos import ActorDTO, AuthenticatedUserDTO, KeycloakGuardPolicyDTO
from archipy.models.dtos.keycloak.owner_dto import OwnerDTO
from archipy.models.dtos.keycloak.token_dtos import (
    KeycloakOrganizationClaimDTO,
    KeycloakTokenClaimsDTO,
    KeycloakUserInfoDTO,
)
from archipy.models.errors import (
    BaseError,
    ConfigurationError,
    InternalError,
    InvalidArgumentError,
    PermissionDeniedError,
    TokenExpiredError,
    UnauthenticatedError,
)
from archipy.models.types.actor_type import ActorType
from archipy.models.types.language_type import LanguageType
from archipy.models.types.owner_type import OwnerType

# Enhanced security scheme with OpenAPI documentation
security = HTTPBearer(scheme_name="OAuth2", description="OAuth2 Access Token", auto_error=False)

# Default language for errors
DEFAULT_LANG = LanguageType.FA

logger = logging.getLogger(__name__)

# Guard against pathological nested ``act`` claims.
_MAX_ACTOR_DEPTH = 8

_REMOTE_CACHE_MAX_SIZE = 1024
_remote_cache: dict[tuple[Any, ...], tuple[float, Any]] = {}
_remote_cache_lock = threading.Lock()


def _remote_cache_ttl(keycloak: KeycloakAdapter | AsyncKeycloakAdapter) -> float:
    """Return the configured remote-lookup cache TTL in seconds (0 means disabled)."""
    return float(getattr(keycloak.configs, "REMOTE_CACHE_TTL_SECONDS", 0) or 0)


def _remote_cache_key(
    keycloak: KeycloakAdapter | AsyncKeycloakAdapter,
    operation: str,
    token_str: str,
    extra: object = None,
) -> tuple[Any, ...]:
    """Build a cache key from a token digest so raw tokens are never kept as keys."""
    digest = hashlib.sha256(token_str.encode()).hexdigest()
    return (id(keycloak.configs), operation, digest, extra)


def _remote_cache_get(key: tuple[Any, ...]) -> tuple[bool, Any]:
    """Return ``(hit, value)`` for a non-expired entry; expired entries are dropped."""
    with _remote_cache_lock:
        entry = _remote_cache.get(key)
        if entry is None:
            return False, None
        expires_at, value = entry
        if time.monotonic() >= expires_at:
            _remote_cache.pop(key, None)
            return False, None
        return True, value


def _remote_cache_set(key: tuple[Any, ...], value: object, ttl: float) -> None:
    """Store a value, evicting expired and then oldest entries when the cache is full."""
    now = time.monotonic()
    with _remote_cache_lock:
        if key not in _remote_cache and len(_remote_cache) >= _REMOTE_CACHE_MAX_SIZE:
            for stale in [k for k, (expires_at, _) in _remote_cache.items() if expires_at <= now]:
                _remote_cache.pop(stale, None)
            while len(_remote_cache) >= _REMOTE_CACHE_MAX_SIZE:
                _remote_cache.pop(next(iter(_remote_cache)), None)
        _remote_cache[key] = (now + ttl, value)


def clear_keycloak_remote_cache() -> None:
    """Drop every cached UserInfo / permission lookup (useful in tests or after a revocation event)."""
    with _remote_cache_lock:
        _remote_cache.clear()


def _cached_sync_lookup[T](
    keycloak: KeycloakAdapter,
    operation: str,
    token_str: str,
    extra: object,
    fetch: Callable[[], T],
) -> T:
    """Run a remote Keycloak lookup through the opt-in TTL cache; only truthy results are cached."""
    ttl = _remote_cache_ttl(keycloak)
    if ttl <= 0:
        return fetch()
    key = _remote_cache_key(keycloak, operation, token_str, extra)
    hit, value = _remote_cache_get(key)
    if hit:
        return value
    value = fetch()
    if value:
        _remote_cache_set(key, value, ttl)
    return value


def _as_userinfo(raw: KeycloakUserInfoDTO | Mapping[str, Any] | None) -> KeycloakUserInfoDTO:
    """Return UserInfo as a DTO; mappings (custom adapters, test doubles) are validated, ``None`` is empty."""
    if isinstance(raw, KeycloakUserInfoDTO):
        return raw
    return KeycloakUserInfoDTO.model_validate(raw or {})


def _as_claims(raw: KeycloakTokenClaimsDTO | Mapping[str, Any] | None) -> KeycloakTokenClaimsDTO:
    """Return decoded token claims as a DTO; mappings are validated, ``None`` is empty."""
    if isinstance(raw, KeycloakTokenClaimsDTO):
        return raw
    return KeycloakTokenClaimsDTO.model_validate(raw or {})


async def _async_userinfo(userinfo: Awaitable[KeycloakUserInfoDTO | Mapping[str, Any] | None]) -> KeycloakUserInfoDTO:
    """Await a UserInfo call and return it as a DTO."""
    return _as_userinfo(await userinfo)


async def _cached_async_lookup[T](
    keycloak: AsyncKeycloakAdapter,
    operation: str,
    token_str: str,
    extra: object,
    fetch: Callable[[], Awaitable[T]],
) -> T:
    """Async variant of :func:`_cached_sync_lookup`."""
    ttl = _remote_cache_ttl(keycloak)
    if ttl <= 0:
        return await fetch()
    key = _remote_cache_key(keycloak, operation, token_str, extra)
    hit, value = _remote_cache_get(key)
    if hit:
        return value
    value = await fetch()
    if value:
        _remote_cache_set(key, value, ttl)
    return value


def _raise_unauthenticated(lang: LanguageType) -> NoReturn:
    """Raise UnauthenticatedError outside try bodies (TRY301)."""
    raise UnauthenticatedError(lang=lang)


def _raise_invalid_argument(argument_name: str, lang: LanguageType) -> NoReturn:
    """Raise InvalidArgumentError outside try bodies (TRY301)."""
    raise InvalidArgumentError(argument_name=argument_name, lang=lang)


@cache
def _shared_sync_adapter() -> KeycloakAdapter:
    """Return a process-wide shared synchronous Keycloak adapter."""
    return KeycloakAdapter()


@cache
def _shared_async_adapter() -> AsyncKeycloakAdapter:
    """Return a process-wide shared asynchronous Keycloak adapter."""
    return AsyncKeycloakAdapter()


def _abort_grpc_sync_if_servicer_context(error: BaseError, context: object) -> None:
    """Abort ``context`` with ``error`` when it is a sync gRPC servicer context."""
    if GRPC_AVAILABLE and isinstance(context, ServicerContext):
        abort_grpc(error, context)


async def _abort_grpc_async_if_servicer_context(error: BaseError, context: object) -> None:
    """Abort ``context`` with ``error`` when it is an async gRPC servicer context."""
    if GRPC_AVAILABLE and isinstance(context, AsyncServicerContext):
        await abort_grpc(error, context)


try:
    from grpc import ServicerContext, StatusCode as _GrpcStatusCode
    from grpc.aio import AbortError as _GrpcAioAbortError, ServicerContext as AsyncServicerContext

    from archipy.helpers.errors.grpc.abort import abort_grpc

    GRPC_AVAILABLE = True

    _AIO_ABORT_ERRORS: tuple[type[BaseException], ...] = (_GrpcAioAbortError,)
except ImportError:
    GRPC_AVAILABLE = False
    _GrpcStatusCode = None
    _AIO_ABORT_ERRORS = ()


def _is_sync_context_abort(error: Exception, context: object) -> bool:
    """Tell whether ``error`` is the bare exception that ``context.abort()`` raises on a sync servicer context.

    Such an exception already carries a deliberate status (set by the handler or an inner decorator) and must
    pass through instead of being rewritten as an internal error.
    """
    code_getter = getattr(context, "code", None)
    if type(error) is not Exception or not callable(code_getter):
        return False
    return code_getter() not in {None, getattr(_GrpcStatusCode, "OK", None)}


def _raise_sync_failure(error: Exception, context: object, lang: LanguageType) -> NoReturn:
    """Abort the sync gRPC call for ``error`` and raise; unexpected failures are hidden behind an internal error."""
    if _is_sync_context_abort(error, context):
        raise error
    if isinstance(error, BaseError):
        _abort_grpc_sync_if_servicer_context(error, context)
        raise error
    logger.error("Unexpected failure in gRPC handler", exc_info=error)
    # Internal details stay in the log; the client only sees a generic error.
    raise InternalError(lang=lang) from error


async def _abort_async_failure(error: Exception, context: object, lang: LanguageType) -> None:
    """Abort the async gRPC call for ``error``; re-raise when the context cannot be aborted."""
    if isinstance(error, _AIO_ABORT_ERRORS):
        raise error
    if context is None:
        raise error
    if isinstance(error, BaseError) and GRPC_AVAILABLE and isinstance(context, AsyncServicerContext):
        await _abort_grpc_async_if_servicer_context(error, context)
        return
    if GRPC_AVAILABLE and isinstance(context, AsyncServicerContext):
        logger.error("Unexpected failure in gRPC handler", exc_info=error)
        await _abort_grpc_async_if_servicer_context(InternalError(lang=lang), context)
        return
    raise error


def _wrap_sync_grpc_handler(
    func: Callable[..., Any],
    authorize: Callable[[object, object], None],
    lang: LanguageType,
) -> Callable[..., Any]:
    """Wrap a sync servicer method so ``authorize`` runs first and the auth context lives for the whole call.

    Generator handlers (response streams) keep the auth context set while the stream is consumed.
    """
    if inspect.isgeneratorfunction(func):

        @functools.wraps(func)
        def stream_wrapper(self: object, request: object, context: object) -> Iterator[object]:
            try:
                authorize(request, context)
                yield from func(self, request, context)
            # Translated to a typed gRPC failure; never swallowed.
            except Exception as error:  # noqa: BLE001
                _raise_sync_failure(error, context, lang)
            finally:
                AuthContextManager.clear_auth_context()

        return stream_wrapper

    @functools.wraps(func)
    def wrapper(self: object, request: object, context: object) -> object:
        try:
            authorize(request, context)
            return func(self, request, context)
        # Translated to a typed gRPC failure; never swallowed.
        except Exception as error:  # noqa: BLE001
            _raise_sync_failure(error, context, lang)
        finally:
            AuthContextManager.clear_auth_context()

    return wrapper


def _wrap_async_grpc_handler(
    func: Callable[..., Any],
    authorize: Callable[[object, object], Awaitable[None]],
    lang: LanguageType,
) -> Callable[..., Any]:
    """Wrap an async servicer method so ``authorize`` runs first and the auth context lives for the whole call.

    Async-generator handlers (response streams) are iterated, not awaited, and keep the auth context set.
    """
    if inspect.isasyncgenfunction(func):

        @functools.wraps(func)
        async def stream_wrapper(self: object, request: object, context: object) -> AsyncIterator[object]:
            try:
                await authorize(request, context)
                async for item in func(self, request, context):
                    yield item
            # Translated to a typed gRPC failure; never swallowed.
            except Exception as error:  # noqa: BLE001
                await _abort_async_failure(error, context, lang)
            finally:
                AuthContextManager.clear_auth_context()

        return stream_wrapper

    @functools.wraps(func)
    async def wrapper(self: object, request: object, context: object) -> object:
        try:
            await authorize(request, context)
            return await func(self, request, context)
        # Translated to a typed gRPC failure; never swallowed.
        except Exception as error:  # noqa: BLE001
            await _abort_async_failure(error, context, lang)
            return None  # the abort ends the call; this satisfies the type checker
        finally:
            AuthContextManager.clear_auth_context()

    return wrapper


def _extract_roles(user_info: KeycloakUserInfoDTO, client_id: str | None) -> set[str]:
    """Collect realm and client roles from a UserInfo response.

    Requires the Keycloak "realm roles" / "client roles" mappers to have "Add to userinfo" enabled,
    otherwise stock Keycloak omits ``realm_access`` and ``resource_access`` from UserInfo.
    """
    roles: set[str] = set(user_info.realm_access.roles or []) if user_info.realm_access else set()
    if client_id and user_info.resource_access and (client_access := user_info.resource_access.get(client_id)):
        roles.update(client_access.roles or [])
    return roles


def _check_resource_access(
    user_info: KeycloakUserInfoDTO,
    resource_uuid: str,
    user_roles: set[str],
    admin_roles: frozenset[str] | None,
    lang: LanguageType,
    resource_type: str | None = None,
) -> None:
    """Verify the caller owns the resource or holds an admin role."""
    sub = user_info.user_uuid
    is_owner = sub == resource_uuid
    is_admin = bool(admin_roles) and not user_roles.isdisjoint(admin_roles)
    if not (is_owner or is_admin):
        additional_data: dict[str, Any] = {"resource_id": resource_uuid}
        if resource_type:
            additional_data["resource_type"] = resource_type
        raise PermissionDeniedError(lang=lang, additional_data=additional_data)


def _check_scopes(
    claims: KeycloakTokenClaimsDTO,
    required_scopes: frozenset[str] | None,
    lang: LanguageType,
) -> None:
    """Require every configured OAuth scope from the verified access token."""
    if required_scopes and not required_scopes.issubset((claims.scope or "").split()):
        raise PermissionDeniedError(lang=lang, additional_data={"reason": "insufficient scope"})


def _check_roles(
    user_roles: set[str],
    required_roles: frozenset[str] | None,
    all_roles_required: bool,
    lang: LanguageType,
) -> None:
    """Apply the same any/all role policy across transports."""
    if required_roles:
        roles_ok = (
            user_roles.issuperset(required_roles) if all_roles_required else not user_roles.isdisjoint(required_roles)
        )
        if not roles_ok:
            raise PermissionDeniedError(
                lang=lang,
                additional_data={"required_roles": list(required_roles)},
            )


async def _check_permissions_async(
    keycloak: AsyncKeycloakAdapter,
    token_str: str,
    required_permissions: tuple[tuple[str, str], ...] | None,
    lang: LanguageType,
) -> None:
    """Require every requested UMA permission."""
    if required_permissions:
        granted = await _cached_async_lookup(
            keycloak,
            "permissions",
            token_str,
            frozenset(required_permissions),
            lambda: keycloak.check_permissions_batch(token_str, required_permissions),
        )
        missing = set(required_permissions) - granted
        if missing:
            raise PermissionDeniedError(
                lang=lang,
                additional_data={"missing_permissions": [f"{r}#{s}" for r, s in missing]},
            )


def _authorize_sync(
    keycloak: KeycloakAdapter,
    token_str: str,
    resource_uuid: str | None,
    policy: KeycloakGuardPolicyDTO,
    lang: LanguageType,
    resource_type: str | None = None,
) -> tuple[KeycloakUserInfoDTO, KeycloakTokenClaimsDTO, set[str]]:
    """Authenticate and authorize a request using local JWT verify and UserInfo.

    Args:
        keycloak: Shared Keycloak adapter instance.
        token_str: Bearer access token.
        resource_uuid: Optional resource identifier for ownership checks.
        policy: Authorization requirements shared by all transports.
        lang: Language for error messages.
        resource_type: Optional resource type label for error payloads.

    Returns:
        Tuple of (user_info, token_info, user_roles).

    Raises:
        TokenExpiredError: If the token fails local validation.
        UnauthenticatedError: If UserInfo cannot be retrieved.
        PermissionDeniedError: If authorization checks fail.
    """
    if not keycloak.validate_token(token_str):
        raise TokenExpiredError(lang=lang)

    token_info = _as_claims(keycloak.get_token_info(token_str))
    if not token_info:
        raise TokenExpiredError(lang=lang)
    _check_scopes(token_info, policy.required_scopes, lang)

    user_info = _cached_sync_lookup(
        keycloak,
        "userinfo",
        token_str,
        None,
        lambda: _as_userinfo(keycloak.get_userinfo(token_str)),
    )
    if not user_info:
        raise UnauthenticatedError(lang=lang)

    user_roles = _extract_roles(user_info, keycloak.configs.CLIENT_ID)

    if resource_uuid is not None:
        _check_resource_access(user_info, resource_uuid, user_roles, policy.admin_roles, lang, resource_type)

    _check_roles(user_roles, policy.required_roles, policy.all_roles_required, lang)

    required_permissions = policy.required_permissions
    if required_permissions:
        granted = _cached_sync_lookup(
            keycloak,
            "permissions",
            token_str,
            frozenset(required_permissions),
            lambda: keycloak.check_permissions_batch(token_str, required_permissions),
        )
        missing = set(required_permissions) - granted
        if missing:
            raise PermissionDeniedError(
                lang=lang,
                additional_data={"missing_permissions": [f"{r}#{s}" for r, s in missing]},
            )

    return user_info, token_info, user_roles


async def _authorize_async(
    keycloak: AsyncKeycloakAdapter,
    token_str: str,
    resource_uuid: str | None,
    policy: KeycloakGuardPolicyDTO,
    lang: LanguageType,
    resource_type: str | None = None,
) -> tuple[KeycloakUserInfoDTO, KeycloakTokenClaimsDTO, set[str]]:
    """Async variant of :func:`_authorize_sync`."""
    if not await keycloak.validate_token(token_str):
        raise TokenExpiredError(lang=lang)

    token_info = _as_claims(await keycloak.get_token_info(token_str))
    if not token_info:
        raise TokenExpiredError(lang=lang)
    _check_scopes(token_info, policy.required_scopes, lang)

    user_info = await _cached_async_lookup(
        keycloak,
        "userinfo",
        token_str,
        None,
        lambda: _async_userinfo(keycloak.get_userinfo(token_str)),
    )
    if not user_info:
        raise UnauthenticatedError(lang=lang)

    user_roles = _extract_roles(user_info, keycloak.configs.CLIENT_ID)

    if resource_uuid is not None:
        _check_resource_access(user_info, resource_uuid, user_roles, policy.admin_roles, lang, resource_type)

    _check_roles(user_roles, policy.required_roles, policy.all_roles_required, lang)

    await _check_permissions_async(keycloak, token_str, policy.required_permissions, lang)

    return user_info, token_info, user_roles


def _parse_actor_chain(token_info: KeycloakTokenClaimsDTO | None) -> list[ActorDTO]:
    """Flatten the nested RFC 8693 ``act`` claim, outermost (current) actor first.

    Per RFC 8693 §4.1 only the outermost actor is the current acting party; inner
    entries are informational history of earlier delegations.
    """
    chain: list[ActorDTO] = []
    act = token_info.act if token_info else None
    while act is not None:
        if len(chain) >= _MAX_ACTOR_DEPTH:
            logger.info("Actor chain truncated at %d entries", _MAX_ACTOR_DEPTH)
            break
        if act.sub:
            chain.append(ActorDTO(id=act.sub, type=ActorType.USER))
        elif client_id := act.client_id or act.azp:
            chain.append(ActorDTO(id=client_id, type=ActorType.CLIENT))
        act = act.act
    return chain


def _selected_organization(
    organizations: dict[str, KeycloakOrganizationClaimDTO],
    scope: str | None,
    required: bool,
    lang: LanguageType,
) -> KeycloakOrganizationClaimDTO | None:
    """Resolve the selected organization from authenticated UserInfo and verified token scopes."""
    valid_organizations = {organization.id: organization for organization in organizations.values() if organization.id}
    if required and organizations and not valid_organizations:
        raise PermissionDeniedError(lang=lang, additional_data={"reason": "invalid organization claim"})
    selected_organization = None
    if "organization:*" not in (scope or "").split():
        if len(valid_organizations) > 1:
            raise PermissionDeniedError(
                lang=lang,
                additional_data={
                    "reason": "multiple organizations selected",
                    "organization_count": len(valid_organizations),
                },
            )
        selected_organization = next(iter(valid_organizations.values()), None)
    if required and selected_organization is None:
        raise PermissionDeniedError(lang=lang, additional_data={"reason": "organization not selected"})
    return selected_organization


def _build_auth_context(
    user_info: KeycloakUserInfoDTO,
    token_str: str,
    user_roles: set[str],
    token_info: KeycloakTokenClaimsDTO | None = None,
    *,
    require_organization: bool = False,
    lang: LanguageType = DEFAULT_LANG,
) -> AuthenticatedUserDTO:
    """Build an :class:`AuthContext` from UserInfo and decoded token claims."""
    user_id = user_info.user_uuid
    if not user_id:
        raise UnauthenticatedError()
    try:
        user_uuid = UUID(user_id)
    except ValueError as error:
        raise UnauthenticatedError(lang=lang, additional_data={"reason": "invalid user UUID"}) from error
    claims = token_info or KeycloakTokenClaimsDTO()
    organization_claim = user_info.organization
    organizations = (
        organization_claim
        if isinstance(organization_claim, dict)
        else {
            alias: KeycloakOrganizationClaimDTO()
            for alias in ([organization_claim] if isinstance(organization_claim, str) else organization_claim or [])
        }
    )
    selected_organization = _selected_organization(organizations, claims.scope, require_organization, lang)
    actors = _parse_actor_chain(token_info)
    if actors:
        logger.info(
            "Impersonated request: subject=%s actors=%s",
            user_id,
            [a.id for a in actors],
        )
    return AuthenticatedUserDTO(
        user_uuid=user_uuid,
        username=user_info.preferred_username or "",
        email=user_info.email or "",
        roles=list(user_roles),
        token=token_str,
        raw_user_info=user_info,
        actor_chain=actors,
        token_info=claims,
        organizations=organizations,
        selected_organization=selected_organization,
    )


# Backward-compatible alias for the previous public name.
AuthContext = AuthenticatedUserDTO


# Solution 1: Using contextvars (Recommended)
_auth_context_var: ContextVar[AuthenticatedUserDTO | None] = ContextVar("auth_context", default=None)


class AuthContextManager:
    """Manager for the authenticated caller of the current gRPC call or FastAPI request."""

    @staticmethod
    def set_auth_context(auth_context: AuthenticatedUserDTO) -> Token[AuthenticatedUserDTO | None]:
        """Set the auth context for the current request.

        Args:
            auth_context: The authenticated caller.

        Returns:
            A token that ``clear_auth_context`` accepts to restore the context that was set before.
        """
        return _auth_context_var.set(auth_context)

    @staticmethod
    def get_auth_context() -> AuthenticatedUserDTO | None:
        """Get the auth context for the current request."""
        return _auth_context_var.get()

    @staticmethod
    def clear_auth_context(token: Token[AuthenticatedUserDTO | None] | None = None) -> None:
        """Clear the auth context for the current request.

        Args:
            token: The value ``set_auth_context`` returned. When given, the context set before that call is restored,
                so nested guards do not drop the outer caller. Without it the context is set to None.
        """
        if token is None:
            _auth_context_var.set(None)
        else:
            _auth_context_var.reset(token)


def resolve_owner(context: AuthenticatedUserDTO) -> OwnerDTO:
    """Resolve one resource owner from an authenticated context without performing authorization.

    Wildcard, incomplete, or inconsistent organization contexts raise PermissionDeniedError.
    Personal ownership uses the subject UUID, never an actor in an impersonation chain.

    Args:
        context: Authenticated caller with validated UUID identifiers.

    Returns:
        Immutable owner identified by both UUID and owner type.

    Raises:
        PermissionDeniedError: If the organization context does not identify one valid owner.
    """
    scopes = (context.token_info.scope or "").split()
    if "organization:*" in scopes:
        raise PermissionDeniedError(additional_data={"reason": "wildcard organization ownership"})
    selected = context.selected_organization
    if selected is not None:
        organizations = list(context.organizations.values())
        if (
            selected.id is None
            or not organizations
            or any(organization.id != selected.id for organization in organizations)
        ):
            raise PermissionDeniedError(additional_data={"reason": "inconsistent organization selection"})
        return OwnerDTO(owner_uuid=selected.id, type=OwnerType.ORGANIZATION, organization=selected)
    if (
        context.organizations
        or context.raw_user_info.organization is not None
        or any(scope == "organization" or scope.startswith("organization:") for scope in scopes)
    ):
        raise PermissionDeniedError(additional_data={"reason": "organization not selected"})
    return OwnerDTO(owner_uuid=context.user_uuid, type=OwnerType.USER, user=context.raw_user_info)


def get_authenticated_owner() -> OwnerDTO:
    """Resolve the current request's owner; raise UnauthenticatedError when no context exists."""
    context = AuthContextManager.get_auth_context()
    if context is None:
        raise UnauthenticatedError()
    return resolve_owner(context)


def get_authenticated_actor() -> ActorDTO:
    """Return the current actor, or the authenticated user when no delegation exists.

    Raises:
        UnauthenticatedError: If no request auth context exists.
    """
    context = AuthContextManager.get_auth_context()
    if context is None:
        raise UnauthenticatedError()
    actor = context.current_actor
    if actor is not None:
        return actor
    return ActorDTO(id=str(context.user_uuid), type=ActorType.USER)


def get_authenticated_actor_and_owner() -> tuple[ActorDTO, OwnerDTO]:
    """Return the acting party and resource owner for the current request.

    Raises:
        UnauthenticatedError: If no request auth context exists.
        PermissionDeniedError: If the organization context does not identify one valid owner.
    """
    return get_authenticated_actor(), get_authenticated_owner()


def _get_keycloak_adapter() -> KeycloakAdapter:
    return _shared_sync_adapter()


def _get_async_keycloak_adapter() -> AsyncKeycloakAdapter:
    return _shared_async_adapter()


def fastapi_auth(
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
) -> Callable[..., Any]:
    """FastAPI dependency for Keycloak authentication and resource-based authorization.

    FastAPI awaits the dependency for both synchronous and asynchronous endpoints. It yields a
    ``KeycloakUserInfoDTO`` and sets :class:`AuthContextManager` for the duration of the request.
    Code below the endpoint can read the caller with ``AuthContextManager.get_auth_context()``.

    Organization details are available as ``auth_context.organizations`` and ``auth_context.selected_organization``.
    A selected organization is optional unless required by the guard or Keycloak configuration.

    Args:
        resource_type_param: The parameter name in the path (e.g., 'user_uuid', 'employee_uuid')
        resource_type: The type of resource being accessed (e.g., 'users', 'employees')
        required_roles: Set of role names that the user must have
        all_roles_required: If True, user must have all specified roles; if False, any role is sufficient
        required_scopes: All required OAuth access-token scopes, matched exactly.
        required_permissions: List of (resource, scope) tuples to check
        admin_roles: Set of roles that grant administrative access to all resources
        lang: Language for error messages
        require_organization: Require a selected organization. Defaults to the configured
            ``KEYCLOAK.TOKEN_VALIDATION.REQUIRE_ORGANIZATION`` value.

    Raises:
        UnauthenticatedError: If no valid Authorization header is provided
        InvalidTokenError: If token is invalid
        TokenExpiredError: If token is expired
        PermissionDeniedError: If user lacks required roles, permissions, or resource access
        InvalidArgumentError: If the path parameter named by resource_type_param is missing from the request
        ConfigurationError: At decoration time, if only one of resource_type and resource_type_param is set
    """
    if (resource_type is not None or resource_type_param is not None) and (
        not resource_type or not resource_type.strip() or not resource_type_param or not resource_type_param.strip()
    ):
        # Setting one side only would silently skip the ownership check, so refuse to build the guard.
        raise ConfigurationError(
            operation="fastapi_auth",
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

    async def dependency(
        request: Request,
        token: HTTPAuthorizationCredentials = Security(security),
        keycloak: AsyncKeycloakAdapter = Depends(_get_async_keycloak_adapter),
    ) -> AsyncIterator[KeycloakUserInfoDTO]:
        if token is None:
            raise UnauthenticatedError(lang=lang)
        token_str = token.credentials

        resource_uuid: str | None = None
        if resource_type and resource_type_param:
            resource_uuid = request.path_params.get(resource_type_param)
            if not resource_uuid:
                raise InvalidArgumentError(argument_name=resource_type_param, lang=lang)

        user_info, token_info, user_roles = await _authorize_async(
            keycloak,
            token_str,
            resource_uuid,
            policy,
            lang,
            resource_type,
        )

        organization_required = (
            keycloak.configs.TOKEN_VALIDATION.REQUIRE_ORGANIZATION
            if policy.require_organization is None
            else policy.require_organization
        )

        # UserInfo without ``sub`` cannot name a caller; keep serving it, as before, without an auth context.
        auth_token = (
            AuthContextManager.set_auth_context(
                _build_auth_context(
                    user_info,
                    token_str,
                    user_roles,
                    token_info,
                    require_organization=organization_required,
                    lang=lang,
                ),
            )
            if user_info.user_uuid or organization_required
            else None
        )
        try:
            yield user_info
        finally:
            if auth_token is not None:
                AuthContextManager.clear_auth_context(auth_token)

    return dependency


def _extract_token_from_metadata(context: object) -> str | None:
    """Extract Bearer token from gRPC metadata."""
    get_metadata = getattr(context, "invocation_metadata", None)
    if get_metadata is None or not callable(get_metadata):
        return None
    invocation_metadata_result = get_metadata()
    if invocation_metadata_result is None:
        return None
    # Keep every value per key: a repeated header is ambiguous and must not silently pick one of them.
    metadata: dict[str, set[str]] = {}
    try:
        for key, value in invocation_metadata_result:
            key_str = (key.decode("utf-8") if isinstance(key, bytes) else str(key)).lower()
            value_str = value.decode("utf-8") if isinstance(value, bytes) else str(value)
            metadata.setdefault(key_str, set()).add(value_str)
    except TypeError, ValueError:
        # If iteration fails, return None
        return None

    for key in ("authorization", "auth", "token"):
        values = metadata.get(key)
        if not values:
            continue
        if len(values) > 1:
            return None
        auth_value = next(iter(values))
        scheme, _, credentials = auth_value.partition(" ")
        if scheme.lower() == "bearer":
            return credentials.strip() or None
        return auth_value

    return None


def _grpc_token_and_resource(
    request: object,
    context: object,
    resource_attribute_name: str | None,
    lang: LanguageType,
) -> tuple[str, str | None]:
    """Return the bearer token and the resource UUID named by ``resource_attribute_name`` for a gRPC call."""
    token_str = _extract_token_from_metadata(context)
    if not token_str:
        _raise_unauthenticated(lang)
    resource_uuid: str | None = None
    if resource_attribute_name:
        resource_uuid = getattr(request, resource_attribute_name, None)
        if not resource_uuid:
            _raise_invalid_argument(resource_attribute_name, lang)
    return token_str, resource_uuid


def grpc_auth(
    required_roles: frozenset[str] | None = None,
    all_roles_required: bool = False,
    required_permissions: tuple[tuple[str, str], ...] | None = None,
    resource_attribute_name: str | None = None,
    admin_roles: frozenset[str] | None = None,
    lang: LanguageType = DEFAULT_LANG,
    *,
    require_organization: bool | None = None,
    required_scopes: frozenset[str] | None = None,
) -> Callable[[Callable], Callable]:
    """Decorate gRPC servicer methods with authentication and authorization, sync or ``async def``.

    The kind of the decorated method (plain, generator, coroutine or async generator) is detected automatically.
    The auth context carries ``organizations`` and ``selected_organization``. A selected organization is optional
    unless required by the guard or Keycloak configuration.

    This decorator handles:
    1. Token validation
    2. Role/permission checking
    3. Passing auth context to business logic

    Resource ownership is handled in the business logic layer.

    Args:
        required_roles: Set of roles, user must have at least one (or all if all_roles_required=True)
        all_roles_required: If True, user must have all required_roles; if False, any one role is sufficient
        required_scopes: All required OAuth access-token scopes, matched exactly.
        required_permissions: Tuple of (resource, scope) pairs that must be satisfied
        resource_attribute_name: Attribute name to extract resource UUID from context for ownership checking
        admin_roles: Set of admin roles that bypass resource ownership checks
        lang: Language for error messages
        require_organization: Require a selected organization. Defaults to the configured
            ``KEYCLOAK.TOKEN_VALIDATION.REQUIRE_ORGANIZATION`` value.

    Returns:
        Decorated function with authentication and authorization
    """
    if resource_attribute_name is not None and not resource_attribute_name.strip():
        raise ConfigurationError(operation="grpc_auth", reason="resource_attribute_name cannot be blank", lang=lang)

    policy = KeycloakGuardPolicyDTO(
        required_scopes=required_scopes,
        required_roles=required_roles,
        all_roles_required=all_roles_required,
        required_permissions=required_permissions,
        admin_roles=admin_roles,
        require_organization=require_organization,
    )

    def authorize_sync(request: object, context: object) -> None:
        token_str, resource_uuid = _grpc_token_and_resource(request, context, resource_attribute_name, lang)
        keycloak = _get_keycloak_adapter()
        user_info, token_info, user_roles = _authorize_sync(
            keycloak,
            token_str,
            resource_uuid,
            policy,
            lang,
        )
        AuthContextManager.set_auth_context(
            _build_auth_context(
                user_info,
                token_str,
                user_roles,
                token_info,
                require_organization=(
                    keycloak.configs.TOKEN_VALIDATION.REQUIRE_ORGANIZATION
                    if policy.require_organization is None
                    else policy.require_organization
                ),
                lang=lang,
            ),
        )

    async def authorize_async(request: object, context: object) -> None:
        token_str, resource_uuid = _grpc_token_and_resource(request, context, resource_attribute_name, lang)
        keycloak = _get_async_keycloak_adapter()
        user_info, token_info, user_roles = await _authorize_async(
            keycloak,
            token_str,
            resource_uuid,
            policy,
            lang,
        )
        AuthContextManager.set_auth_context(
            _build_auth_context(
                user_info,
                token_str,
                user_roles,
                token_info,
                require_organization=(
                    keycloak.configs.TOKEN_VALIDATION.REQUIRE_ORGANIZATION
                    if policy.require_organization is None
                    else policy.require_organization
                ),
                lang=lang,
            ),
        )

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        if inspect.iscoroutinefunction(func) or inspect.isasyncgenfunction(func):
            return _wrap_async_grpc_handler(func, authorize_async, lang)
        return _wrap_sync_grpc_handler(func, authorize_sync, lang)

    return decorator


__all__ = [
    "AuthContextManager",
    "clear_keycloak_remote_cache",
    "fastapi_auth",
    "get_authenticated_actor",
    "get_authenticated_actor_and_owner",
    "get_authenticated_owner",
    "grpc_auth",
    "resolve_owner",
]
