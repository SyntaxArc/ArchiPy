import asyncio
import json
import time
from contextlib import ExitStack, contextmanager
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import grpc
import grpc.aio
import httpx
from behave import given, step, then, when
from fastapi import BackgroundTasks, Depends, FastAPI
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from features.test_helpers import get_current_scenario_context

from archipy.adapters.keycloak import auth as keycloak_auth
from archipy.adapters.keycloak.adapters import AsyncKeycloakAdapter
from archipy.adapters.keycloak.auth import AuthContextManager
from archipy.helpers.errors.fastapi import setup_exception_handlers
from archipy.models.dtos.keycloak.auth_dtos import AuthenticatedUserDTO, KeycloakGuardPolicyDTO
from archipy.models.dtos.keycloak.authz_dtos import (
    KeycloakAuthzPolicyRequestDTO,
    KeycloakAuthzResourceRequestDTO,
    KeycloakAuthzScopeRequestDTO,
)
from archipy.models.dtos.keycloak.authz_policy_dtos import (
    KeycloakAuthzPolicyRoleDTO,
    KeycloakAuthzRolePolicyRequestDTO,
)
from archipy.models.dtos.keycloak.client_scope_dtos import KeycloakClientScopeRequestDTO
from archipy.models.dtos.keycloak.organization_dtos import (
    KeycloakOrganizationDomainRequestDTO,
    KeycloakOrganizationRequestDTO,
)
from archipy.models.dtos.keycloak.protocol_mapper_config_dtos import (
    KeycloakOidcAudienceMapperConfigDTO,
    KeycloakOidcHardcodedClaimMapperConfigDTO,
    KeycloakOidcOrganizationMembershipMapperConfigDTO,
)
from archipy.models.dtos.keycloak.realm_dtos import KeycloakRealmRequestDTO
from archipy.models.dtos.keycloak.token_dtos import KeycloakOrganizationClaimDTO
from archipy.models.errors import BaseError


class _Aborted(Exception):
    """Raised by the fake servicer contexts, like a real gRPC abort."""


class _FakeSyncServicerContext(grpc.ServicerContext):
    def __init__(self, metadata):
        self._metadata = metadata
        self.abort_code = None
        self.abort_message = None
        self.trailing = None

    def invocation_metadata(self):
        return self._metadata

    def set_trailing_metadata(self, trailing):
        self.trailing = trailing

    def abort(self, code, details):
        self.abort_code = code
        self.abort_message = details
        raise _Aborted


class _FakeAsyncServicerContext(grpc.aio.ServicerContext):
    def __init__(self, metadata):
        self._metadata = metadata
        self.abort_code = None
        self.abort_message = None
        self.trailing = None

    def invocation_metadata(self):
        return self._metadata

    def set_trailing_metadata(self, trailing):
        self.trailing = trailing

    async def abort(self, code, details, trailing_metadata=()):
        self.abort_code = code
        self.abort_message = details
        raise _Aborted


# The gRPC contexts are ABCs; the fakes only implement what the decorators touch.
_FakeSyncServicerContext.__abstractmethods__ = frozenset()
_FakeAsyncServicerContext.__abstractmethods__ = frozenset()


class _RealisticSyncServicerContext(_FakeSyncServicerContext):
    """Aborts like grpc's real sync context: record the status, then raise a bare ``Exception``."""

    def __init__(self, metadata):
        super().__init__(metadata)
        self.abort_calls = 0
        self._code = None

    def code(self):
        return self._code

    def abort(self, code, details):
        self.abort_calls += 1
        self._code = self.abort_code = code
        self.abort_message = details
        raise Exception  # noqa: TRY002 - this is what grpc does


class _RealisticAsyncServicerContext(_FakeAsyncServicerContext):
    """Aborts like grpc's real aio context: raise ``grpc.aio.AbortError`` once the status is recorded."""

    def __init__(self, metadata):
        super().__init__(metadata)
        self.abort_calls = 0

    async def abort(self, code, details, trailing_metadata=()):
        self.abort_calls += 1
        self.abort_code = code
        self.abort_message = details
        raise grpc.aio.AbortError("Locally aborted.")


_RealisticSyncServicerContext.__abstractmethods__ = frozenset()
_RealisticAsyncServicerContext.__abstractmethods__ = frozenset()


class _PlainContext:
    """Not a gRPC servicer context: only exposes metadata."""

    def __init__(self, metadata):
        self._metadata = metadata

    def invocation_metadata(self):
        return self._metadata


def _ctx(context):
    return get_current_scenario_context(context)


def _split(value):
    return [v for v in value.split(",") if v]


def _auth_kwargs(scenario_context):
    kwargs = scenario_context.get("auth_kwargs")
    if kwargs is None:
        kwargs = {}
        scenario_context.store("auth_kwargs", kwargs)
    return kwargs


def _path_params(scenario_context):
    params = scenario_context.get("path_params")
    if params is None:
        params = {}
        scenario_context.store("path_params", params)
    return params


def _request_attrs(scenario_context):
    attrs = scenario_context.get("request_attrs")
    if attrs is None:
        attrs = {}
        scenario_context.store("request_attrs", attrs)
    return attrs


def _handler_calls(scenario_context):
    calls = scenario_context.get("handler_calls")
    if calls is None:
        calls = []
        scenario_context.store("handler_calls", calls)
    return calls


def _real_sync_adapter(scenario_context):
    adapter = getattr(scenario_context, "adapter", None)
    assert adapter is not None, "a configured Keycloak adapter is required first"
    return adapter


@contextmanager
def _real_keycloak_adapters(scenario_context):
    """Point keycloak auth at adapters configured for the real Keycloak container client.

    The sync adapter is the scenario adapter created by the keycloak adapter steps. The async adapter is built
    fresh from the same configuration so it binds to the running event loop.
    """
    sync_adapter = _real_sync_adapter(scenario_context)
    # The remote cache is keyed by the identity of the adapter configuration, so every call of a scenario must see
    # the same configuration object.
    async_configs = scenario_context.get("async_configs")
    if async_configs is None:
        async_configs = sync_adapter.configs.model_copy()
        scenario_context.store("async_configs", async_configs)
    async_adapter = AsyncKeycloakAdapter(async_configs)
    with ExitStack() as stack:
        stack.enter_context(patch.object(keycloak_auth, "_shared_sync_adapter", lambda: sync_adapter))
        stack.enter_context(patch.object(keycloak_auth, "_shared_async_adapter", lambda: async_adapter))
        if scenario_context.get("claims_unreadable"):

            async def _no_claims_async(_token):
                return {}

            stack.enter_context(patch.object(sync_adapter, "get_token_info", lambda _token: {}))
            stack.enter_context(patch.object(async_adapter, "get_token_info", _no_claims_async))
        yield


@contextmanager
def _adapters_for_call(scenario_context):
    with _real_keycloak_adapters(scenario_context):
        yield


AUTH_REALM = "auth-realm"


@given("a keycloak auth realm with a client")
def step_keycloak_auth_realm_with_client(context):
    """Create the realm and client every keycloak auth scenario needs, talking to Keycloak directly."""
    step_keycloak_auth_realm_with_client_via(context, "direct")


@given("a keycloak auth realm with a client via {via}")
def step_keycloak_auth_realm_with_client_via(context, via):
    """Create the realm and client every keycloak auth scenario needs, directly or through Envoy."""
    context.execute_steps(
        f"""
        Given a configured sync Keycloak adapter via {via}
        And I create a realm named "{AUTH_REALM}" with display name "Auth Realm" using sync adapter
        And I create a client named "auth-client" in realm "{AUTH_REALM}" with service accounts and update adapter using sync adapter
        """,
    )
    keycloak_auth.clear_keycloak_remote_cache()
    context.add_cleanup(keycloak_auth.clear_keycloak_remote_cache)
    AuthContextManager.clear_auth_context()
    context.add_cleanup(AuthContextManager.clear_auth_context)


@given(
    'a keycloak auth realm with user "{username}" holding realm role "{role}" and an access token',
)
def step_keycloak_auth_realm_with_user_token(context, username, role):
    """Realm, client, a user with the realm role and a real access token for that user."""
    step_keycloak_auth_realm_with_user_token_via(context, username, role, "direct")


@given(
    'a keycloak auth realm with user "{username}" holding realm role "{role}" and an access token via {via}',
)
def step_keycloak_auth_realm_with_user_token_via(context, username, role, via):
    """Realm, client, a user with the realm role and a real access token, directly or through Envoy."""
    step_keycloak_auth_realm_with_client_via(context, via)
    context.execute_steps(
        f"""
        Given I create a user with username "{username}" and password "pass123" using sync adapter
        And I create a realm role named "{role}" with description "Reader" using sync adapter
        And I assign realm role "{role}" to user "{username}" using sync adapter
        And the keycloak auth access token of user "{username}" is obtained with password "pass123"
        """,
    )


@given("the keycloak auth adapter caches remote lookups for {seconds:g} seconds")
def step_keycloak_auth_cache_ttl(context, seconds):
    configs = _real_sync_adapter(_ctx(context)).configs
    # The adapter shares the global Keycloak configuration, so the previous value must come back after the scenario.
    previous = configs.REMOTE_CACHE_TTL_SECONDS
    configs.REMOTE_CACHE_TTL_SECONDS = seconds
    context.add_cleanup(lambda: setattr(configs, "REMOTE_CACHE_TTL_SECONDS", previous))


@given("the keycloak auth adapter cannot read the claims of issued tokens")
def step_keycloak_auth_claims_unreadable(context):
    _ctx(context).store("claims_unreadable", True)


@when('the keycloak auth sessions of user "{username}" are cleared')
def step_keycloak_auth_clear_sessions(context, username):
    sc = _ctx(context)
    _real_sync_adapter(sc).clear_user_sessions(_user_id(sc, username))


@when('the keycloak auth permission granting scope "{scope}" on resource "{resource}" of client "{client}" is deleted')
def step_keycloak_auth_delete_permission(context, scope, resource, client):
    sc = _ctx(context)
    adapter = _real_sync_adapter(sc)
    internal_id = sc.get(f"client_{client}").internal_client_id
    permission_name = f"{resource}-{scope}-permission"
    permission_id = next(
        p["id"] for p in adapter.admin_adapter.get_client_authz_permissions(internal_id) if p["name"] == permission_name
    )
    adapter.delete_client_authz_policy(internal_id, permission_id)


@when("the keycloak auth cached lookups expire")
def step_keycloak_auth_cache_expires(context):
    with keycloak_auth._remote_cache_lock:
        for key, (_, value) in list(keycloak_auth._remote_cache.items()):
            keycloak_auth._remote_cache[key] = (0.0, value)


@given('the keycloak {surface} auth requires any of roles "{roles}"')
def step_keycloak_auth_any_roles(context, surface, roles):
    _auth_kwargs(_ctx(context)).update(required_roles=frozenset(_split(roles)), all_roles_required=False)


@given('the keycloak fastapi auth requires all roles "{roles}"')
def step_keycloak_auth_all_roles(context, roles):
    _auth_kwargs(_ctx(context)).update(required_roles=frozenset(_split(roles)), all_roles_required=True)


@given('the keycloak fastapi auth requires permissions "{perms}"')
def step_keycloak_auth_required_permissions(context, perms):
    pairs = tuple(tuple(p.split("#")) for p in _split(perms))
    _auth_kwargs(_ctx(context)).update(required_permissions=pairs)


@given('the keycloak fastapi auth guards resource type "{rtype}" by path parameter "{param}"')
def step_keycloak_auth_guard_resource(context, rtype, param):
    _auth_kwargs(_ctx(context)).update(resource_type=rtype, resource_type_param=param)


@given('the keycloak fastapi auth sets only its {argument} to "{value}"')
def step_keycloak_auth_guard_one_argument(context, argument, value):
    key = {"resource type": "resource_type", "path parameter": "resource_type_param"}[argument]
    _auth_kwargs(_ctx(context)).update({key: value})


@given('the keycloak fastapi auth treats roles "{roles}" as admin roles')
def step_keycloak_auth_admin_roles(context, roles):
    _auth_kwargs(_ctx(context)).update(admin_roles=frozenset(_split(roles)))


@given('the keycloak auth request path parameter "{name}" is "{value}"')
def step_keycloak_auth_path_param(context, name, value):
    _path_params(_ctx(context))[name] = value


@when('the keycloak auth fastapi dependency is called with token "{token}"')
async def step_keycloak_auth_call_dependency(context, token):
    await _call_dependency(context, HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))


@when("the keycloak auth fastapi dependency is called without credentials")
async def step_keycloak_auth_call_dependency_anonymous(context):
    await _call_dependency(context, None)


async def _call_dependency(context, credentials):
    sc = _ctx(context)
    request = SimpleNamespace(path_params=dict(_path_params(sc)), state=SimpleNamespace())
    sc.store("request", request)
    kwargs = dict(_auth_kwargs(sc))
    try:
        with _adapters_for_call(sc):
            dependency = keycloak_auth.fastapi_auth(**kwargs)
            generator = dependency(request, credentials, keycloak_auth._get_async_keycloak_adapter())
            try:
                result = await anext(generator)
                sc.store("auth_context_during", AuthContextManager.get_auth_context())
            finally:
                await generator.aclose()
        sc.store("result", result)
    except BaseError as error:
        sc.store("error", error)
    sc.store("auth_context_after", AuthContextManager.get_auth_context())


@then('the keycloak auth context holds user "{username}" while the dependency is active')
def step_keycloak_auth_context_during(context, username):
    auth_context = _ctx(context).get("auth_context_during")
    assert auth_context is not None, "the auth context was not set"
    assert auth_context.username == username, f"expected {username}, got {auth_context.username}"


@then("the request state has no Keycloak auth fields")
def step_keycloak_auth_state_has_no_fields(context):
    state = _ctx(context).get("request").state
    assert not vars(state), vars(state)


@then("the keycloak auth context is cleared after the dependency ends")
def step_keycloak_auth_context_after(context):
    assert _ctx(context).get("auth_context_after") is None


@then('the keycloak auth call fails with error code "{code}"')
def step_keycloak_auth_error_code(context, code):
    sc = _ctx(context)
    error = sc.get("error")
    assert error is not None, "expected an error but the call succeeded"
    assert error.code == code, f"expected {code}, got {error.code}"


@then('the keycloak auth error lists required roles "{roles}"')
def step_keycloak_auth_error_roles(context, roles):
    error = _ctx(context).get("error")
    assert sorted(error.additional_data["required_roles"]) == sorted(_split(roles))


@then('the keycloak auth error lists missing permission "{perm}"')
def step_keycloak_auth_error_missing_permission(context, perm):
    error = _ctx(context).get("error")
    assert error.additional_data["missing_permissions"] == [perm]


@then("the keycloak auth context has an empty actor chain")
def step_keycloak_auth_context_empty_chain(context):
    assert not _ctx(context).get("auth_context_during").actor_chain


# gRPC


@given('the keycloak grpc auth reads the resource from request attribute "{attr}"')
def step_keycloak_auth_grpc_resource_attr(context, attr):
    _auth_kwargs(_ctx(context)).update(resource_attribute_name=attr)


@given("the keycloak auth grpc handler is a response stream")
def step_keycloak_auth_grpc_stream(context):
    _ctx(context).store("handler_stream", True)


@given("the keycloak auth grpc handler aborts the servicer context itself")
def step_keycloak_auth_grpc_handler_aborts(context):
    _ctx(context).store("handler_aborts", True)


@then('the keycloak auth servicer context was aborted exactly once with status "{status}"')
def step_keycloak_auth_aborted_once(context, status):
    sc = _ctx(context)
    assert sc.get("aborted"), f"context not aborted, error={sc.get('error')!r}"
    grpc_context = sc.get("grpc_context")
    assert grpc_context.abort_calls == 1, f"expected one abort, got {grpc_context.abort_calls}"
    assert grpc_context.abort_code == getattr(grpc.StatusCode, status)


@then('the keycloak auth error should not expose "{text}"')
def step_keycloak_auth_error_hides(context, text):
    error = _ctx(context).get("error")
    assert error is not None, "expected an error but the call succeeded"
    exposed = f"{error.additional_data} {error.get_message()}"
    assert text not in exposed, f"the error exposed {text!r}: {exposed}"


@given("the keycloak auth grpc handler crashes with a runtime failure")
def step_keycloak_auth_grpc_crash(context):
    _ctx(context).store("handler_crash", True)


def _make_handler(sc):
    calls = _handler_calls(sc)

    def handler(self, request, ctx):
        _record(calls)
        if sc.get("ownership_resolver"):
            return _resolve_request_owner(sc)
        if sc.get("handler_crash"):
            raise RuntimeError("boom")
        if sc.get("handler_aborts"):
            ctx.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "slow down")
        return "handled"

    async def async_handler(self, request, ctx):
        _record(calls)
        if sc.get("ownership_resolver"):
            return _resolve_request_owner(sc)
        if sc.get("handler_crash"):
            raise RuntimeError("boom")
        if sc.get("handler_aborts"):
            await ctx.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "slow down")
        return "handled"

    def stream_handler(self, request, ctx):
        _record(calls)
        yield "a"
        yield "b"

    async def async_stream_handler(self, request, ctx):
        _record(calls)
        yield "a"
        yield "b"

    if sc.get("handler_stream"):
        return stream_handler, async_stream_handler
    return handler, async_handler


def _record(calls):
    auth = AuthContextManager.get_auth_context()
    calls.append(auth)


async def _invoke_grpc(context, mode, metadata, plain=False):
    sc = _ctx(context)
    handler, async_handler = _make_handler(sc)
    kwargs = dict(_auth_kwargs(sc))
    realistic = bool(sc.get("handler_aborts"))
    if plain:
        grpc_context = _PlainContext(metadata)
    elif mode == "sync":
        grpc_context = (_RealisticSyncServicerContext if realistic else _FakeSyncServicerContext)(metadata)
    else:
        grpc_context = (_RealisticAsyncServicerContext if realistic else _FakeAsyncServicerContext)(metadata)
    sc.store("grpc_context", grpc_context)
    request = SimpleNamespace(**_request_attrs(sc))
    streaming = bool(sc.get("handler_stream"))
    try:
        with _adapters_for_call(sc):
            if mode == "sync":
                wrapped = keycloak_auth.grpc_auth(**kwargs)(handler)
                result = wrapped(object(), request, grpc_context)
                if streaming:
                    result = ",".join(result)
            else:
                wrapped = keycloak_auth.grpc_auth(**kwargs)(async_handler)
                if streaming:
                    result = ",".join([item async for item in wrapped(object(), request, grpc_context)])
                else:
                    result = await wrapped(object(), request, grpc_context)
        sc.store("handler_result", result)
    except BaseError as error:
        sc.store("error", error)
    except _Aborted:
        sc.store("aborted", True)
    except Exception as error:
        if not (realistic and (type(error) is Exception or isinstance(error, grpc.aio.AbortError))):
            raise
        sc.store("aborted", True)


@when('the keycloak auth {mode} grpc handler is invoked with bearer token "{token}"')
async def step_keycloak_auth_grpc_bearer(context, mode, token):
    await _invoke_grpc(context, mode, (("authorization", f"Bearer {token}"),))


@when('the keycloak auth {mode} grpc handler is invoked with bearer token "{token}" on a plain context')
async def step_keycloak_auth_grpc_bearer_plain(context, mode, token):
    await _invoke_grpc(context, mode, (("authorization", f"Bearer {token}"),), plain=True)


@when('the keycloak auth {mode} grpc handler is invoked with metadata key "{key}" value "{value}"')
async def step_keycloak_auth_grpc_metadata(context, mode, key, value):
    await _invoke_grpc(context, mode, ((key, value),))


@when('the keycloak auth {mode} grpc handler is invoked with duplicate bearer tokens "{first}" and "{second}"')
async def step_keycloak_auth_grpc_duplicate_tokens(context, mode, first, second):
    await _invoke_grpc(context, mode, (("authorization", f"Bearer {first}"), ("authorization", f"Bearer {second}")))


@when("the keycloak auth {mode} grpc handler is invoked without metadata")
async def step_keycloak_auth_grpc_no_metadata(context, mode):
    await _invoke_grpc(context, mode, ())


@when("the keycloak auth {mode} grpc handler is invoked without metadata on a plain context")
async def step_keycloak_auth_grpc_no_metadata_plain(context, mode):
    await _invoke_grpc(context, mode, (), plain=True)


@then('the keycloak auth grpc handler returned "{value}"')
def step_keycloak_auth_grpc_returned(context, value):
    assert _ctx(context).get("handler_result") == value


@then("the keycloak auth grpc handler did not run")
def step_keycloak_auth_grpc_not_run(context):
    assert _handler_calls(_ctx(context)) == []


@then('the keycloak auth servicer context was aborted with status "{status}"')
def step_keycloak_auth_aborted(context, status):
    sc = _ctx(context)
    assert sc.get("aborted"), f"context not aborted, error={sc.get('error')!r}"
    assert sc.get("grpc_context").abort_code == getattr(grpc.StatusCode, status)


# AuthContextManager


@given("no keycloak auth context is set")
def step_keycloak_auth_no_context(context):
    AuthContextManager.clear_auth_context()
    context.add_cleanup(AuthContextManager.clear_auth_context)


@step('the keycloak auth context is set for user "{sub}"')
def step_keycloak_auth_set_context(context, sub):
    AuthContextManager.set_auth_context(
        AuthenticatedUserDTO(
            user_uuid=sub,
            username=f"{sub}-name",
            email=f"{sub}@example.com",
            roles=["reader"],
            token="secret-token",
            raw_user_info={"sub": sub},
        ),
    )
    context.add_cleanup(AuthContextManager.clear_auth_context)


@when('the keycloak auth context of user "{sub}" is set and then cleared with its token')
def step_keycloak_auth_nested_context(context, sub):
    token = AuthContextManager.set_auth_context(
        AuthenticatedUserDTO(user_uuid=sub, username=sub, email="", roles=[], token="t", raw_user_info={"sub": sub}),
    )
    assert AuthContextManager.get_auth_context().user_uuid == UUID(sub)
    AuthContextManager.clear_auth_context(token)


@when("the keycloak auth context is cleared by the manager")
def step_keycloak_auth_clear_context(context):
    AuthContextManager.clear_auth_context()


@then('the keycloak auth context belongs to user "{sub}"')
def step_keycloak_auth_context_user(context, sub):
    auth = AuthContextManager.get_auth_context()
    assert auth is not None and auth.user_uuid == UUID(sub)


@then("the keycloak auth context is cleared")
def step_keycloak_auth_context_cleared(context):
    assert AuthContextManager.get_auth_context() is None


# Real Keycloak container flows


def _user_id(sc, username):
    user_id = sc.get(f"user_id_{username}")
    assert user_id, f"user {username} was not created"
    return user_id


def _access_token(sc, username):
    token = (sc.get("access_tokens") or {}).get(username)
    assert token, f"no access token obtained for user {username}"
    return token


def _expose_roles_in_userinfo(adapter):
    """Add realm and client role claims to the UserInfo response of the current realm.

    keycloak auth reads roles from UserInfo, but stock Keycloak only puts ``realm_access`` and ``resource_access``
    in the access token. The ``roles`` client scope mappers must have "Add to userinfo" enabled.
    """
    admin = adapter.admin_adapter
    roles_scope = next(scope for scope in admin.get_client_scopes() if scope["name"] == "roles")
    for mapper in admin.get_client_scope(roles_scope["id"]).get("protocolMappers", []):
        if mapper["protocolMapper"] in ("oidc-usermodel-realm-role-mapper", "oidc-usermodel-client-role-mapper"):
            mapper["config"]["userinfo.token.claim"] = "true"
            admin.update_mapper_in_client_scope(roles_scope["id"], mapper["id"], mapper)


@given('the keycloak auth access token of user "{username}" is obtained with password "{password}"')
def step_keycloak_auth_obtain_token(context, username, password):
    sc = _ctx(context)
    _expose_roles_in_userinfo(_real_sync_adapter(sc))
    token_response = _real_sync_adapter(sc).get_token(username, password)
    assert token_response and token_response.access_token, "Keycloak issued no access token"
    tokens = sc.get("access_tokens") or {}
    tokens[username] = token_response.access_token
    sc.store("access_tokens", tokens)


@given('Keycloak UserInfo reports subject "{subject}" for user "{username}"')
def step_keycloak_auth_userinfo_subject(context, subject, username):
    scenario = _ctx(context)
    adapter = _real_sync_adapter(scenario)
    client_id = scenario.get("client_auth-client").internal_client_id
    mapper = adapter.add_client_mapper_with_config(
        client_id,
        "malformed-userinfo-subject",
        KeycloakOidcHardcodedClaimMapperConfigDTO(
            claim_name="sub",
            claim_value=subject,
            json_type_label="String",
            access_token_claim=False,
            id_token_claim=False,
            userinfo_token_claim=True,
            introspection_token_claim=False,
        ),
    )
    context.add_cleanup(adapter.remove_client_mapper, client_id, mapper.id)
    token = _access_token(scenario, username)
    assert adapter.get_token_info(token).sub == _user_id(scenario, username)
    assert adapter.get_userinfo(token).user_uuid == subject


@when('the protected identity endpoint is called with the access token of user "{username}"')
async def step_keycloak_auth_malformed_identity_request(context, username):
    scenario = _ctx(context)
    app = FastAPI()
    setup_exception_handlers(app)

    @app.get("/identity", dependencies=[Depends(keycloak_auth.fastapi_auth())])
    async def identity():
        scenario.store("identity_endpoint_ran", True)
        return {"authenticated": True}

    scenario.store("fastapi_app", app)
    await _request_app(context, "/identity", {"Authorization": f"Bearer {_access_token(scenario, username)}"})


@then("the protected identity endpoint rejects the caller as unauthenticated")
def step_keycloak_auth_malformed_identity_rejected(context):
    scenario = _ctx(context)
    response = scenario.get("app_response")
    assert response.status_code == 401, f"{response.status_code}: {response.text}"
    assert response.json()["error"] == "UNAUTHENTICATED", response.text
    assert not scenario.get("identity_endpoint_ran")


@given('the keycloak auth realm "{realm}" has an access token lifespan of {seconds:d} seconds')
def step_keycloak_auth_token_lifespan(context, realm, seconds):
    adapter = _real_sync_adapter(_ctx(context))
    adapter.update_realm(realm, config=KeycloakRealmRequestDTO(access_token_lifespan=seconds))


@when("the keycloak auth access token lifespan has elapsed")
def step_keycloak_auth_wait_expiry(context):
    # Fixed delay (not a polling loop): the token's exp claim is the only observable.
    time.sleep(3)


@given(
    'the keycloak auth client "{client}" guards resource "{resource}" with scopes "{scopes}" '
    'and grants scope "{scope}" to realm role "{role}"',
)
def step_keycloak_auth_uma_setup(context, client, resource, scopes, scope, role):
    sc = _ctx(context)
    adapter = _real_sync_adapter(sc)
    internal_id = sc.get(f"client_{client}").internal_client_id
    admin = adapter.admin_adapter

    admin_client = admin.get_client(internal_id)
    if not admin_client.get("authorizationServicesEnabled"):
        admin_client["authorizationServicesEnabled"] = True
        admin.update_client(internal_id, admin_client)

    resource_type = f"urn:{client}:resources:{resource}"
    adapter.create_client_authz_resource(
        internal_id,
        KeycloakAuthzResourceRequestDTO(
            name=resource,
            type=resource_type,
            scopes=[KeycloakAuthzScopeRequestDTO(name=name) for name in _split(scopes)],
        ),
        skip_exists=True,
    )
    resource_id = next(r["_id"] for r in admin.get_client_authz_resources(internal_id) if r["name"] == resource)
    scope_id = next(s["id"] for s in admin.get_client_authz_scopes(internal_id) if s["name"] == scope)
    role_id = admin.get_realm_role(role)["id"]

    policy_name = f"{resource}-{role}-policy"
    adapter.create_client_authz_role_based_policy(
        internal_id,
        KeycloakAuthzRolePolicyRequestDTO(
            name=policy_name,
            logic="POSITIVE",
            decision_strategy="UNANIMOUS",
            roles=[KeycloakAuthzPolicyRoleDTO(id=role_id)],
        ),
        skip_exists=True,
    )
    policy_id = next(p["id"] for p in admin.get_client_authz_policies(internal_id) if p["name"] == policy_name)
    permission_name = f"{resource}-{scope}-permission"
    if not any(p["name"] == permission_name for p in admin.get_client_authz_permissions(internal_id)):
        adapter.create_client_authz_scope_permission(
            KeycloakAuthzPolicyRequestDTO(
                name=permission_name,
                type="scope",
                logic="POSITIVE",
                decision_strategy="UNANIMOUS",
                resources=[resource_id],
                scopes=[scope_id],
                policies=[policy_id],
            ),
            internal_id,
        )


@given('the keycloak auth request path parameter "{name}" is the id of user "{username}"')
def step_keycloak_auth_path_param_user(context, name, username):
    sc = _ctx(context)
    _path_params(sc)[name] = _user_id(sc, username)


@given('the keycloak auth grpc request attribute "{name}" is the id of user "{username}"')
def step_keycloak_auth_request_attr_user(context, name, username):
    sc = _ctx(context)
    _request_attrs(sc)[name] = _user_id(sc, username)


@when('the keycloak auth fastapi dependency is called with the access token of user "{username}"')
async def step_keycloak_auth_call_with_user_token(context, username):
    sc = _ctx(context)
    token = _access_token(sc, username)
    await _call_dependency(context, HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))


@when('the keycloak auth {mode} grpc handler is invoked with the bearer access token of user "{username}"')
async def step_keycloak_auth_grpc_user_bearer(context, mode, username):
    sc = _ctx(context)
    await _invoke_grpc(context, mode, (("authorization", f"Bearer {_access_token(sc, username)}"),))


@when('the keycloak auth {mode} grpc handler is invoked with the raw access token of user "{username}"')
async def step_keycloak_auth_grpc_user_raw(context, mode, username):
    sc = _ctx(context)
    await _invoke_grpc(context, mode, (("authorization", _access_token(sc, username)),))


@then('the keycloak auth dependency returns the user info of user "{username}"')
def step_keycloak_auth_result_user(context, username):
    sc = _ctx(context)
    assert sc.get("error") is None, f"unexpected error {sc.get('error')!r}"
    info = sc.get("result")
    assert info.user_uuid == _user_id(sc, username)
    assert info.preferred_username == username
    assert info.email == f"{username}@test.com"
    auth = sc.get("auth_context_during")
    assert auth.raw_user_info == info
    assert auth.token_info.sub == str(auth.user_uuid)


@then('the keycloak auth context user roles include "{roles}"')
def step_keycloak_auth_context_roles_include(context, roles):
    sc = _ctx(context)
    assert sc.get("error") is None, f"unexpected error {sc.get('error')!r}"
    actual_roles = sc.get("auth_context_during").roles
    missing = set(_split(roles)) - set(actual_roles)
    assert not missing, f"missing roles {missing}; got {actual_roles}"


@then('the keycloak auth grpc handler ran as user "{username}" with roles including "{roles}"')
def step_keycloak_auth_grpc_ran_as(context, username, roles):
    sc = _ctx(context)
    assert sc.get("error") is None and not sc.get("aborted"), f"call failed: {sc.get('error')!r}"
    calls = _handler_calls(sc)
    assert len(calls) == 1, f"handler ran {len(calls)} times"
    auth = calls[0]
    assert isinstance(auth, AuthenticatedUserDTO)
    assert auth.user_uuid == UUID(_user_id(sc, username)), (auth.user_uuid, _user_id(sc, username))
    assert auth.username == username, auth.username
    assert auth.token.get_secret_value() == _access_token(sc, username), "token differs"
    assert not set(_split(roles)) - set(auth.roles), auth.roles


@when(
    'the keycloak auth {mode} grpc handler is invoked with the bearer access token of user "{username}" on a plain context',
)
async def step_keycloak_auth_grpc_user_bearer_plain(context, mode, username):
    sc = _ctx(context)
    await _invoke_grpc(context, mode, (("authorization", f"Bearer {_access_token(sc, username)}"),), plain=True)


@when(
    'the keycloak auth {mode} grpc handler is invoked with the access token of user "{username}" under authorization scheme "{scheme}"',
)
async def step_keycloak_auth_grpc_scheme(context, mode, username, scheme):
    sc = _ctx(context)
    await _invoke_grpc(context, mode, (("authorization", f"{scheme} {_access_token(sc, username)}"),))


@when(
    'the keycloak auth {mode} grpc handler is invoked with a conflicting bearer token "{other}" next to the access token of user "{username}"',
)
async def step_keycloak_auth_grpc_conflicting(context, mode, other, username):
    sc = _ctx(context)
    metadata = (("authorization", f"Bearer {_access_token(sc, username)}"), ("authorization", f"Bearer {other}"))
    await _invoke_grpc(context, mode, metadata)


# A real FastAPI app: the auth context must reach async and sync endpoints, background tasks and streamed bodies


def _caller_name():
    auth_context = AuthContextManager.get_auth_context()
    return auth_context.username if auth_context is not None else None


@given("a FastAPI app whose routes are guarded by the keycloak fastapi auth")
def step_keycloak_auth_fastapi_app(context):
    sc = _ctx(context)
    guard = keycloak_auth.fastapi_auth(**_auth_kwargs(sc))
    app = FastAPI()
    background_seen = []
    sc.store("background_seen", background_seen)

    @app.get("/async")
    async def async_route(user: dict = Depends(guard)):  # noqa: B008
        return {"username": _caller_name()}

    @app.get("/sync")
    def sync_route(user: dict = Depends(guard)):  # noqa: B008
        return {"username": _caller_name()}

    @app.get("/background")
    async def background_route(tasks: BackgroundTasks, user: dict = Depends(guard)):  # noqa: B008
        tasks.add_task(lambda: background_seen.append(_caller_name()))
        return {"username": _caller_name()}

    @app.get("/stream")
    async def stream_route(user: dict = Depends(guard)):  # noqa: B008
        async def body():
            yield f"{_caller_name()}|"
            await asyncio.sleep(0)
            yield f"{_caller_name()}"

        return StreamingResponse(body())

    @app.get("/open")
    async def open_route():
        return {"username": _caller_name()}

    sc.store("fastapi_app", app)


@when('the guarded app is requested at "{path}" with the access token of user "{username}"')
async def step_keycloak_auth_request_with_token(context, path, username):
    await _request_app(context, path, {"Authorization": f"Bearer {_access_token(_ctx(context), username)}"})


@when('the guarded app is requested at "{path}" without credentials')
async def step_keycloak_auth_request_anonymous(context, path):
    await _request_app(context, path, {})


async def _request_app(context, path, headers):
    sc = _ctx(context)
    transport = httpx.ASGITransport(app=sc.get("fastapi_app"))
    with _adapters_for_call(sc):
        async with httpx.AsyncClient(transport=transport, base_url="http://guarded") as client:
            sc.store("app_response", await client.get(path, headers=headers))


@then('the app response reports the caller "{username}" every time it reads the auth context')
def step_keycloak_auth_response_caller(context, username):
    response = _ctx(context).get("app_response")
    assert response.status_code == 200, f"{response.status_code}: {response.text}"
    reported = response.text.count(username)
    assert reported >= 1, response.text
    assert "null" not in response.text and "None" not in response.text, response.text


@then('the background task saw the caller "{username}"')
def step_keycloak_auth_background_caller(context, username):
    assert _ctx(context).get("background_seen") == [username]


@then("the app response reports no caller")
def step_keycloak_auth_response_no_caller(context):
    response = _ctx(context).get("app_response")
    assert response.status_code == 200, f"{response.status_code}: {response.text}"
    assert response.json() == {"username": None}


@given('user "{username}" belongs to {count:d} organizations with organization IDs enabled in UserInfo')
def step_organization_token_memberships(context, username, count):
    scenario_context = _ctx(context)
    adapter = _real_sync_adapter(scenario_context)
    user_id = _user_id(scenario_context, username)
    organizations = {}
    for index in range(count):
        alias = f"scope-{uuid4().hex}"
        domain = "test.com" if index == 0 else f"{alias}.test.com"
        organization_id = adapter.create_organization(
            name=alias,
            alias=alias,
            config=KeycloakOrganizationRequestDTO(
                attributes={"plan": ["team"]},
                domains=[KeycloakOrganizationDomainRequestDTO(name=domain)],
            ),
        )
        assert organization_id, "Keycloak created no organization"
        context.add_cleanup(adapter.delete_organization, organization_id)
        adapter.organization_user_add(user_id=user_id, organization_id=organization_id)
        organizations[alias] = UUID(organization_id)
    scenario_context.store("token_organizations", organizations)
    organization_scope = adapter.get_client_scope_by_name("organization")
    assert organization_scope is not None, "Keycloak has no organization client scope"
    scope = adapter.get_client_scope(organization_scope.id)
    mapper = next(m for m in scope.protocol_mappers if m.protocol_mapper == "oidc-organization-membership-mapper")
    adapter.update_client_scope_mapper_config(
        scope.id,
        mapper.id,
        mapper.name,
        KeycloakOidcOrganizationMembershipMapperConfigDTO(
            claim_name="organization",
            add_organization_id=True,
            add_organization_attributes=True,
            add_organization_domain=True,
            access_token_claim=False,
            id_token_claim=False,
            userinfo_token_claim=True,
        ),
    )
    client_id = adapter.get_client_id(adapter.configs.CLIENT_ID)
    adapter.add_client_optional_client_scope(client_id, scope.id, KeycloakClientScopeRequestDTO())


@given("the default organization requirement is {required}")
def step_organization_config_requirement(context, required):
    configs = _real_sync_adapter(_ctx(context)).configs
    previous = configs.TOKEN_VALIDATION.REQUIRE_ORGANIZATION
    configs.TOKEN_VALIDATION.REQUIRE_ORGANIZATION = required == "true"
    context.add_cleanup(lambda: setattr(configs.TOKEN_VALIDATION, "REQUIRE_ORGANIZATION", previous))


@given('the organization requirement of the guard is "{required}"')
def step_organization_guard_requirement(context, required):
    if required != "default":
        _auth_kwargs(_ctx(context))["require_organization"] = required == "true"


@when('user "{username}" obtains a token with organization scope "{scope}"')
@when('user "{username}" obtains a token with organization scope "{scope}" for {transport}')
def step_organization_issue_token(context, username, scope, transport="fastapi"):
    scenario_context = _ctx(context)
    adapter = _real_sync_adapter(scenario_context)
    organizations = scenario_context.get("token_organizations")
    if transport == "mcp":
        client_id = adapter.get_client_id(adapter.configs.CLIENT_ID)
        audience = adapter.add_client_mapper_with_config(
            client_id, "guard-audience", KeycloakOidcAudienceMapperConfigDTO(included_custom_audience="orders-api"),
        )
        context.add_cleanup(adapter.remove_client_mapper, client_id, audience.id)
        if scope != "personal":
            org = adapter.get_client_scope_by_name("organization")
            mapper = next(
                m for m in adapter.get_client_scope(org.id).protocol_mappers
                if m.protocol_mapper == "oidc-organization-membership-mapper"
            )
            adapter.update_client_scope_mapper_config(
                org.id, mapper.id, mapper.name,
                KeycloakOidcOrganizationMembershipMapperConfigDTO(
                    claim_name="organization", add_organization_id=True, add_organization_attributes=True,
                    add_organization_domain=True, access_token_claim=True, userinfo_token_claim=True,
                ),
            )
    if scope == "selected":
        alias = next(iter(organizations))
        requested_scope = f"openid organization:{alias}"
        expected_organizations = {alias: organizations[alias]}
    elif scope == "multiple":
        requested_scope = "openid " + " ".join(f"organization:{alias}" for alias in organizations)
        expected_organizations = organizations
    elif scope in {"aliases", "aliases-selected"}:
        organization_scope = adapter.get_client_scope_by_name("organization")
        mapper = next(
            mapper
            for mapper in adapter.get_client_scope(organization_scope.id).protocol_mappers
            if mapper.protocol_mapper == "oidc-organization-membership-mapper"
        )
        adapter.update_client_scope_mapper_config(
            organization_scope.id,
            mapper.id,
            mapper.name,
            KeycloakOidcOrganizationMembershipMapperConfigDTO(
                claim_name="organization",
                access_token_claim=transport == "mcp",
                id_token_claim=False,
                userinfo_token_claim=True,
            ),
        )
        requested_scope = (
            f"openid organization:{next(iter(organizations))}"
            if scope == "aliases-selected"
            else "openid organization:*"
        )
        expected_organizations = dict.fromkeys(organizations)
    elif scope == "all":
        requested_scope = "openid organization:*"
        expected_organizations = organizations
    else:
        requested_scope = "openid"
        expected_organizations = {}
    response = adapter._openid_adapter.token(username=username, password="pass123", scope=requested_scope)
    verified_claims = adapter.get_token_info(response["access_token"])
    assert verified_claims is not None, "Keycloak token verification failed"
    if transport != "mcp":
        assert "organization" not in verified_claims.to_dict(), "Organization details leaked into the access token"
    scenario_context.store("access_tokens", {username: response["access_token"]})
    scenario_context.store("organization_scope", scope)
    scenario_context.store("expected_organizations", expected_organizations)
    scenario_context.store(
        "expected_selected_organization", next(iter(expected_organizations.values())) if scope == "selected" else None,
    )


async def _call_mcp_guard(scenario, username, *, ownership=False):
    from fastmcp import Client
    from fastmcp.exceptions import ToolError
    from archipy.adapters.keycloak.mcp import create_keycloak_mcp, mcp_auth
    from features.test_helpers_mcp import mcp_transport

    config = _real_sync_adapter(scenario).configs.model_copy(deep=True)
    config.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "orders-api"
    app = FastAPI()
    server = create_keycloak_mcp(app, config)

    @server.tool(auth=mcp_auth(**_auth_kwargs(scenario)))
    async def inspect_identity() -> str:
        scenario.store("organization_auth_context", AuthContextManager.get_auth_context())
        if ownership:
            try:
                scenario.store("handler_result", _resolve_request_owner(scenario))
            except keycloak_auth.PermissionDeniedError as exc:
                scenario.store("owner_denied", True)
                raise ToolError("Ownership denied") from exc
        return "ok"

    async with app.router.lifespan_context(app):
        token = _access_token(scenario, username)
        if scenario.get("organization_scope") == "multiple":
            # Ambiguous claims are rejected before the MCP client can initialize.
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
                for method, params in (("tools/list", {}), ("tools/call", {"name": "inspect_identity"})):
                    response = await http.post(
                        "/mcp",
                        headers={"Authorization": f"Bearer {token}"},
                        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                    )
                    assert response.status_code == 403, response.status_code
                scenario.store("mcp_http_denied", True)
                return
        async with Client(mcp_transport(app, token, "http://localhost/mcp")) as client:
            names = [tool.name for tool in await client.list_tools()]
            result = await client.call_tool("inspect_identity", raise_on_error=False)
            scenario.store("mcp_names", names)
            scenario.store("mcp_denied", result.is_error)


def _resolve_request_owner(scenario):
    auth_context = AuthContextManager.get_auth_context()
    assert auth_context is not None, "the guard did not authenticate the caller"
    scenario.store("ownership_authenticated_context", auth_context)
    if scenario.get("ownership_resolver") == "explicit":
        actor = keycloak_auth.get_authenticated_actor()
        owner = keycloak_auth.resolve_owner(auth_context)
    else:
        actor, owner = keycloak_auth.get_authenticated_actor_and_owner()
    assert actor.type.value == "USER"
    assert actor.id == str(auth_context.user_uuid)
    return owner.model_dump(mode="json")


@when('the {transport} endpoint resolves ownership using "{resolver}" for user "{username}"')
async def step_authenticated_ownership_endpoint(context, transport, resolver, username):
    scenario = _ctx(context)
    scenario.store("ownership_resolver", resolver)
    scenario.store("ownership_transport", transport)
    if transport == "mcp":
        await _call_mcp_guard(scenario, username, ownership=True)
        return
    if transport != "fastapi":
        mode = transport.split()[1]
        await _invoke_grpc(context, mode, (("authorization", f"Bearer {_access_token(scenario, username)}"),))
        return
    app = FastAPI()
    setup_exception_handlers(app)

    @app.get("/owner", dependencies=[Depends(keycloak_auth.fastapi_auth(**_auth_kwargs(scenario)))])
    async def owner_endpoint():
        return _resolve_request_owner(scenario)

    scenario.store("fastapi_app", app)
    await _request_app(context, "/owner", {"Authorization": f"Bearer {_access_token(scenario, username)}"})


@then('the authenticated ownership outcome is "{outcome}" for user "{username}"')
def step_authenticated_ownership_outcome(context, outcome, username):
    scenario = _ctx(context)
    # Rejection must come from ownership resolution after successful authentication, not from the guard.
    assert scenario.get("ownership_authenticated_context") is not None
    if scenario.get("ownership_transport") == "mcp":
        assert scenario.get("mcp_names") == ["inspect_identity"]
        assert scenario.get("mcp_denied") == (outcome == "denied")
        if outcome == "denied":
            assert scenario.get("owner_denied")
            return
        result = scenario.get("handler_result")
    elif scenario.get("ownership_transport") == "fastapi":
        response = scenario.get("app_response")
        expected_status = 403 if outcome == "denied" else 200
        assert response.status_code == expected_status, f"{response.status_code}: {response.text}"
        result = response.json()
        if outcome == "denied":
            assert result["error"] == "PERMISSION_DENIED", result
            return
    else:
        if outcome == "denied":
            step_keycloak_auth_aborted(context, "PERMISSION_DENIED")
            assert scenario.get("handler_result") is None
            return
        assert not scenario.get("aborted") and scenario.get("error") is None
        result = scenario.get("handler_result")
    expected_uuid = (
        UUID(_user_id(scenario, username))
        if outcome == "USER"
        else scenario.get("expected_selected_organization")
    )
    assert expected_uuid is not None
    assert result["owner_uuid"] == str(expected_uuid) and result["type"] == outcome, result
    if outcome == "USER":
        assert result["organization"] is None
        assert result["user"]["sub"] == _user_id(scenario, username)
        assert result["user"]["preferred_username"] == username
    else:
        assert result["user"] is None
        assert result["organization"]["id"] == str(expected_uuid)
        assert result["organization"]["plan"] == ["team"]


@when('the organization {transport} guard is called for user "{username}"')
async def step_organization_call_guard(context, transport, username):
    scenario_context = _ctx(context)
    scenario_context.store("organization_transport", transport)
    if transport == "mcp":
        await _call_mcp_guard(scenario_context, username)
        return
    if transport != "fastapi":
        mode = transport.split()[1]
        await _invoke_grpc(context, mode, (("authorization", f"Bearer {_access_token(scenario_context, username)}"),))
        return
    app = FastAPI()
    setup_exception_handlers(app)

    @app.get("/organization", dependencies=[Depends(keycloak_auth.fastapi_auth(**_auth_kwargs(scenario_context)))])
    async def organization_route():
        auth_context = AuthContextManager.get_auth_context()
        scenario_context.store("organization_auth_context", auth_context)
        return {"username": auth_context.username}

    scenario_context.store("fastapi_app", app)
    await _request_app(
        context, "/organization", {"Authorization": f"Bearer {_access_token(scenario_context, username)}"},
    )


@then('the organization guard outcome is "{outcome}"')
def step_organization_guard_outcome(context, outcome):
    scenario_context = _ctx(context)
    if scenario_context.get("organization_transport") == "mcp":
        if scenario_context.get("mcp_http_denied"):
            assert outcome == "denied" and scenario_context.get("organization_auth_context") is None
            return
        assert scenario_context.get("mcp_denied") == (outcome == "denied")
        assert scenario_context.get("mcp_names") == ([] if outcome == "denied" else ["inspect_identity"])
        auth_context = scenario_context.get("organization_auth_context")
    elif scenario_context.get("organization_transport") == "fastapi":
        response = scenario_context.get("app_response")
        expected_status = 200 if outcome == "accepted" else 403
        assert response.status_code == expected_status, f"{response.status_code}: {response.text}"
        auth_context = scenario_context.get("organization_auth_context")
    else:
        if outcome == "denied":
            step_keycloak_auth_aborted(context, "PERMISSION_DENIED")
            assert not _handler_calls(scenario_context)
            return
        assert not scenario_context.get("aborted"), scenario_context.get("error")
        calls = _handler_calls(scenario_context)
        assert len(calls) == 1, calls
        auth_context = calls[0]
    if outcome == "denied":
        assert auth_context is None
        return
    assert isinstance(auth_context, AuthenticatedUserDTO), auth_context
    assert all(
        isinstance(organization, KeycloakOrganizationClaimDTO) for organization in auth_context.organizations.values()
    )
    actual_organizations = {alias: organization.id for alias, organization in auth_context.organizations.items()}
    assert actual_organizations == scenario_context.get("expected_organizations"), actual_organizations
    for organization in auth_context.organizations.values():
        if organization.id is None:
            assert organization.domain is None
            continue
        assert organization.model_extra.get("plan") == ["team"], organization
        expected_domain = (
            "test.com" if organization.id == next(iter(scenario_context.get("token_organizations").values())) else None
        )
        assert organization.domain == expected_domain, organization
    selected_organization = auth_context.selected_organization
    expected_selected_organization = scenario_context.get("expected_selected_organization")
    if expected_selected_organization is None:
        assert selected_organization is None, selected_organization
    else:
        assert isinstance(selected_organization, KeycloakOrganizationClaimDTO), selected_organization
        assert selected_organization.id == expected_selected_organization


@given("the organizations have these attributes")
def step_organization_custom_attributes(context):
    scenario_context = _ctx(context)
    adapter = _real_sync_adapter(scenario_context)
    attributes = {row["attribute"]: json.loads(row["values"]) for row in context.table}
    for organization_id in scenario_context.get("token_organizations").values():
        organization = adapter.get_organization(str(organization_id))
        adapter.update_organization(
            str(organization_id),
            config=KeycloakOrganizationRequestDTO(
                name=organization.name,
                alias=organization.alias,
                enabled=organization.enabled,
                attributes=attributes,
                domains=[
                    KeycloakOrganizationDomainRequestDTO(name=domain.name, verified=domain.verified)
                    for domain in organization.domains or []
                ],
            ),
        )
        organization = adapter.get_organization(str(organization_id))
        assert organization.attributes == attributes, organization
    scenario_context.store("expected_organization_attributes", attributes)


@then("organization DTOs expose the configured attributes and preserve them when serialized")
def step_organization_attributes_preserved(context):
    scenario_context = _ctx(context)
    if scenario_context.get("organization_transport") == "mcp":
        assert not scenario_context.get("mcp_denied")
        auth_context = scenario_context.get("organization_auth_context")
    elif scenario_context.get("organization_transport") == "fastapi":
        response = scenario_context.get("app_response")
        assert response.status_code == 200, f"{response.status_code}: {response.text}"
        auth_context = scenario_context.get("organization_auth_context")
    else:
        assert not scenario_context.get("aborted"), scenario_context.get("error")
        calls = _handler_calls(scenario_context)
        assert len(calls) == 1, calls
        auth_context = calls[0]
    assert isinstance(auth_context, AuthenticatedUserDTO), auth_context
    expected_attributes = scenario_context.get("expected_organization_attributes")
    expected_organizations = scenario_context.get("expected_organizations")
    assert set(auth_context.organizations) == set(expected_organizations)
    serialized_context = auth_context.model_dump(mode="json")
    for alias, organization in auth_context.organizations.items():
        assert isinstance(organization, KeycloakOrganizationClaimDTO), organization
        assert organization.id == expected_organizations[alias]
        assert organization.model_extra == expected_attributes, organization.model_extra
        payload = organization.to_dict()
        for name, values in expected_attributes.items():
            assert payload[name] == values, payload
        assert "attributes" not in payload, payload
        restored = KeycloakOrganizationClaimDTO.model_validate(payload)
        assert restored == organization, (restored, organization)
        assert serialized_context["organizations"][alias]["departments"] == ["engineering", "support"]
    if scenario_context.get("expected_selected_organization") is not None:
        selected_organization = auth_context.selected_organization
        assert isinstance(selected_organization, KeycloakOrganizationClaimDTO), selected_organization
        assert selected_organization.model_extra == expected_attributes, selected_organization
        assert serialized_context["selected_organization"]["plan"] == ["enterprise"]
    else:
        assert auth_context.selected_organization is None


@given('the keycloak guard requires OAuth scopes "{scopes}" via {style}')
def step_required_oauth_scopes(context, scopes, style):
    required = frozenset(_split(scopes))
    kwargs = _auth_kwargs(_ctx(context))
    if style == "policy":
        policy = KeycloakGuardPolicyDTO(required_scopes=required)
        kwargs.update(**policy)
    else:
        assert style == "inline"
        kwargs["required_scopes"] = required


@then("all Keycloak guards accept unpacked policies and reject duplicate arguments")
def step_unpack_guard_policy(context):
    from archipy.adapters.keycloak.mcp import mcp_auth

    policy = KeycloakGuardPolicyDTO(required_scopes=frozenset({"orders.read"}), require_organization=True)
    assert {**policy} == policy.model_dump()
    for guard in (keycloak_auth.fastapi_auth, keycloak_auth.grpc_auth, mcp_auth):
        assert callable(guard(**policy))
        try:
            guard(**policy, require_organization=False)
        except TypeError as error:
            assert "require_organization" in str(error)
            continue
        raise AssertionError(f"{guard.__name__} accepted duplicate settings")
