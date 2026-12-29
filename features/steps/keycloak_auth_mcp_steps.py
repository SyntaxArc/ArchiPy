"""Exercise Keycloak MCP guards through FastAPI and real HTTP transport messages."""

from behave import given, then, when
from features.test_helpers_mcp import mcp_transport
from behave.runner import Context

from archipy.configs.base_config import BaseConfig
from archipy.helpers.utils.app_utils import AppUtils


def _application(auth, calls: list[int]):
    from fastmcp.server.auth import require_scopes
    from fastmcp.server.middleware import AuthMiddleware
    from archipy.adapters.keycloak.mcp import require_tool_auth

    app = AppUtils.create_fastapi_app(BaseConfig())
    users = app.mcp("/tools/v1", auth=auth, middleware=[AuthMiddleware(auth=require_tool_auth)])
    history = app.mcp("/history/mcp", auth=auth, middleware=[AuthMiddleware(auth=require_tool_auth)])
    admin = app.mcp("/admin/mcp", auth=auth, middleware=[AuthMiddleware(auth=require_tool_auth)])

    @users.tool(auth=require_scopes("openid"))
    @app.get("/orders/{order_id}")
    async def read(order_id: int) -> int:
        calls.append(order_id)
        return order_id

    history.tool(name="history", auth=require_scopes("openid"))(read)
    admin.tool(name="write", auth=require_scopes("orders.write"))(read)
    users.tool(name="unlisted")(read)

    @app.get("/status")
    async def status():
        return {"ready": True}

    return app


async def _exercise_client(app, token: str, calls: list[int]) -> None:
    from fastmcp import Client

    async with app.router.lifespan_context(app):
        async with Client(mcp_transport(app, token, "http://localhost/admin/mcp")) as admin:
            assert await admin.list_tools() == []
            result = await admin.call_tool("write", {"order_id": 1}, raise_on_error=False)
            assert result.is_error
        transport = mcp_transport(app, token, "http://localhost/tools/v1")
        async with Client(transport) as client:
            assert [tool.name for tool in await client.list_tools()] == ["read"]
            for name, value in [("read", "bad"), ("write", 1), ("unlisted", 1), ("status", 1)]:
                result = await client.call_tool(name, {"order_id": value}, raise_on_error=False)
                assert result.is_error
            assert calls == []
            result = await client.call_tool("read", {"order_id": 42})
            assert result.data == 42
            assert calls == [42]


@then("MCP accepts only current Keycloak tokens for the configured issuer and audience")
def keycloak_mcp(context: Context) -> None:
    import asyncio
    import time

    import time_machine
    from fastapi.testclient import TestClient
    from features.test_helpers import get_current_scenario_context

    from archipy.adapters.keycloak.mcp import KeycloakMCPVerifier

    scenario = get_current_scenario_context(context)
    config = scenario.adapter.configs.model_copy(deep=True)
    config.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "orders-api"
    token = scenario.get("mcp_token")
    calls = []

    def rejected(app, bearer: str | None) -> None:
        headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
        with TestClient(app, base_url="http://localhost") as client:
            for method, params in [("tools/list", {}), ("tools/call", {"name": "read", "arguments": {"order_id": 1}})]:
                result = client.post(
                    "/tools/v1",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": method,
                        "params": params,
                    },
                )
                assert result.status_code == 401, result.status_code
        assert calls == []

    app = _application(KeycloakMCPVerifier(config), calls)
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get("/status").json() == {"ready": True}
        assert client.post("/mcp").status_code == 404
        assert client.post("/tools/v1", headers={"Host": "evil.example.org"}).status_code == 421
    rejected(app, None)
    rejected(app, "malformed")
    rejected(app, token[:-8] + "invalid0")
    with time_machine.travel(time.time() + scenario.get("expires_in") + 5):
        rejected(app, token)
    config.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "another-service"
    rejected(_application(KeycloakMCPVerifier(config), calls), token)
    config.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "orders-api"
    config.TOKEN_VALIDATION.EXPECTED_ISSUER = "https://wrong.example.org"
    rejected(_application(KeycloakMCPVerifier(config), calls), token)
    asyncio.run(_exercise_client(app, token, calls))
    with TestClient(app) as client:
        assert client.get("/orders/17").json() == 17
    assert calls == [42, 17]


@then("MCP authentication rejects a missing Keycloak audience")
def missing_audience(context: Context) -> None:
    from archipy.adapters.keycloak.mcp import KeycloakMCPVerifier
    from archipy.models.errors import ConfigurationError

    config = BaseConfig().KEYCLOAK
    config.SERVER_URL = "https://sso.example.org"
    config.TOKEN_VALIDATION.EXPECTED_AUDIENCE = None
    try:
        KeycloakMCPVerifier(config)
    except ConfigurationError as exc:
        assert "audience" in exc.additional_data["reason"]
        return
    raise AssertionError("Missing audience was accepted")


@when('Keycloak issues an MCP token with "{selection}" ownership and "{delegation}" delegation')
def issue_identity(context: Context, selection: str, delegation: str) -> None:
    from features.test_helpers import get_current_scenario_context
    from archipy.models.dtos.keycloak.protocol_mapper_config_dtos import (
        KeycloakOidcAudienceMapperConfigDTO,
        KeycloakOidcHardcodedClaimMapperConfigDTO,
        KeycloakOidcOrganizationMembershipMapperConfigDTO,
    )

    scenario = get_current_scenario_context(context)
    adapter = scenario.adapter
    client = adapter.get_client_id(adapter.configs.CLIENT_ID)
    audience_mapper = adapter.add_client_mapper_with_config(
        client,
        "mcp-audience",
        KeycloakOidcAudienceMapperConfigDTO(included_custom_audience="orders-api"),
    )
    context.add_cleanup(adapter.remove_client_mapper, client, audience_mapper.id)
    subject = scenario.get("user_id_orguser")
    actor = {"direct": subject, "user": "44444444-4444-4444-8444-444444444444", "client": "orders-client"}[delegation]
    if delegation != "direct":
        actor_mapper = adapter.add_client_mapper_with_config(
            client,
            "mcp-actor",
            KeycloakOidcHardcodedClaimMapperConfigDTO(
                claim_name="act.sub" if delegation == "user" else "act.client_id",
                claim_value=actor,
                json_type_label="String",
            ),
        )
        context.add_cleanup(adapter.remove_client_mapper, client, actor_mapper.id)
    scope = "openid"
    owner = subject
    if selection == "selected":
        alias, owner = next(iter(scenario.get("token_organizations").items()))
        scope += f" organization:{alias}"
        organization = adapter.get_client_scope_by_name("organization")
        mapper = next(
            m
            for m in adapter.get_client_scope(organization.id).protocol_mappers
            if m.protocol_mapper == "oidc-organization-membership-mapper"
        )
        adapter.update_client_scope_mapper_config(
            organization.id,
            mapper.id,
            mapper.name,
            KeycloakOidcOrganizationMembershipMapperConfigDTO(
                claim_name="organization",
                add_organization_id=True,
                access_token_claim=True,
                userinfo_token_claim=True,
            ),
        )
    response = adapter._openid_adapter.token(username="orguser", password="pass123", scope=scope)
    scenario.store("expires_in", response["expires_in"])
    scenario.store("mcp_token", response["access_token"])
    scenario.store("mcp_ids", [str(owner), str(actor)])


@then('the MCP identity components return the "{owner}" owner and "{actor}" actor')
async def identity_tool(context: Context, owner: str, actor: str) -> None:
    from features.test_helpers import get_current_scenario_context
    from archipy.adapters.keycloak.auth import get_authenticated_actor_and_owner
    from archipy.adapters.keycloak.mcp import create_keycloak_mcp, mcp_auth
    from fastmcp.server.auth import require_scopes
    from fastmcp import Client

    scenario = get_current_scenario_context(context)
    config = BaseConfig()
    kc = scenario.adapter.configs.model_copy(deep=True)
    kc.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "orders-api"

    app = AppUtils.create_fastapi_app(config)
    server = create_keycloak_mcp(app, kc)

    records = {"mine": (owner, scenario.get("mcp_ids")[0]), "foreign": (owner, "other")}

    @server.tool(auth=mcp_auth(required_scopes=frozenset({"openid"})))
    async def order(order_id: str) -> str:
        from fastmcp.exceptions import ToolError

        acting, resource = get_authenticated_actor_and_owner()
        if records.get(order_id) != (resource.type.value, str(resource.owner_uuid)):
            raise ToolError("Order unavailable")
        return acting.id

    @server.tool(auth=[require_scopes("openid"), mcp_auth(require_organization=owner == "ORGANIZATION")])
    async def identity() -> list[str]:
        acting, resource = get_authenticated_actor_and_owner()
        return [resource.type.value, acting.type.value, str(resource.owner_uuid), acting.id]

    from fastmcp import Context as MCPContext
    from fastmcp.dependencies import CurrentContext
    from fastmcp.resources.base import ResourceResult

    guard = mcp_auth(require_organization=owner == "ORGANIZATION")

    @server.resource("identity://self/info", auth=guard)
    async def current_identity(ctx: MCPContext = CurrentContext()) -> ResourceResult:
        assert ctx.request_id is not None
        return ResourceResult("|".join(await identity()), cache_scope="public", ttl_ms=60000)

    @server.prompt(auth=guard)
    async def describe_identity(ctx: MCPContext = CurrentContext()) -> str:
        assert ctx.request_id is not None
        return "|".join(await identity())

    async with app.router.lifespan_context(app):
        async with Client(mcp_transport(app, scenario.get("mcp_token"), "http://localhost/mcp")) as client:
            assert (await client.call_tool("order", {"order_id": "mine"})).data == scenario.get("mcp_ids")[1]
            for order_id in ("foreign", "unknown"):
                assert (await client.call_tool("order", {"order_id": order_id}, raise_on_error=False)).is_error
            result = await client.call_tool("identity")
            assert result.data == [owner, actor, *scenario.get("mcp_ids")], result.data
            expected = "|".join(result.data)
            resource = await client.read_resource_mcp("identity://self/info")
            assert resource.contents[0].text == expected
            assert resource.cache_scope == "private" and resource.ttl_ms == 0
            prompt = await client.get_prompt("describe_identity")
            assert prompt.messages[0].content.text == expected


@then('the MCP client on "{path}" can call "{allowed}" but cannot call "{excluded}"')
async def endpoint_tools(context: Context, path: str, allowed: str, excluded: str) -> None:
    from fastmcp import Client
    from features.test_helpers import get_current_scenario_context

    from archipy.adapters.keycloak.mcp import KeycloakMCPVerifier

    scenario = get_current_scenario_context(context)
    config = scenario.adapter.configs.model_copy(deep=True)
    config.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "orders-api"
    calls = []
    app = _application(KeycloakMCPVerifier(config), calls)
    async with app.router.lifespan_context(app):
        async with Client(mcp_transport(app, scenario.get("mcp_token"), f"http://localhost{path}")) as client:
            assert [tool.name for tool in await client.list_tools()] == [allowed]
            denied = await client.call_tool(excluded, {"order_id": 1}, raise_on_error=False)
            assert denied.is_error and not calls
            result = await client.call_tool(allowed, {"order_id": 2})
            assert result.data == 2 and calls == [2]


@then("MCP checks roles, permissions, organization and ownership before running tools")
async def check_tool_policy(context: Context) -> None:
    from fastmcp import Client
    from features.test_helpers import get_current_scenario_context

    from archipy.adapters.keycloak.mcp import KeycloakMCPMiddleware, KeycloakMCPVerifier, mcp_auth
    from archipy.models.errors import ConfigurationError

    scenario = get_current_scenario_context(context)
    config = scenario.adapter.configs.model_copy(deep=True)
    config.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "orders-api"
    app = AppUtils.create_fastapi_app(BaseConfig())
    verifier = KeycloakMCPVerifier(config)
    server = app.mcp(auth=verifier, middleware=[KeycloakMCPMiddleware()])
    calls = []

    async def read(user_id: str = "") -> str:
        calls.append(user_id)
        return user_id

    for partial in ({"resource_type": "users"}, {"resource_type_param": "user_id"}):
        try:
            mcp_auth(**partial)
        except ConfigurationError:
            continue
        raise AssertionError("Incomplete ownership policy accepted")

    reader = frozenset({"auth-reader"})
    mixed = reader | {"missing"}
    own = {"resource_type": "users", "resource_type_param": "user_id"}
    permission = (("auth-doc", "read"),)
    policies = {
        "any_role": mcp_auth(required_roles=mixed, required_scopes=frozenset({"openid"})),
        "partial_scope": mcp_auth(required_scopes=frozenset({"openid", "orders.write"})),
        "wrong_case": mcp_auth(required_scopes=frozenset({"OpenID"})),
        "both": mcp_auth(required_roles=reader | {"auth-operator"}, all_roles_required=True),
        "missing": mcp_auth(required_roles=mixed, all_roles_required=True),
        "organization": mcp_auth(require_organization=True),
        "owner": mcp_auth(**own),
        "admin": mcp_auth(**own, admin_roles=reader),
        "restricted": mcp_auth(**own, admin_roles=reader, required_roles=frozenset({"missing"})),
        "granted": mcp_auth(required_permissions=permission),
        "partial": mcp_auth(required_permissions=(*permission, ("auth-doc", "write"))),
    }
    for name, guard in policies.items():
        server.tool(name=name, auth=guard)(read)
    app.mcp("/bare", auth=verifier).tool(name="owner", auth=policies["owner"])(read)
    subject = str(scenario.get("user_id_orguser"))
    token = scenario.get("mcp_token")
    async with app.router.lifespan_context(app):
        async with Client(mcp_transport(app, token, "http://localhost/mcp")) as client:
            names = {tool.name for tool in await client.list_tools()}
            assert names == {"any_role", "both", "owner", "admin", "granted"}, names
            for name in policies.keys() - names:
                assert (await client.call_tool(name, {"user_id": subject}, raise_on_error=False)).is_error
            for args in ({}, {"user_id": ""}, {"user_id": "other"}):
                assert (await client.call_tool("owner", args, raise_on_error=False)).is_error
            assert not calls
            for name in names:
                value = "other" if name == "admin" else subject
                assert (await client.call_tool(name, {"user_id": value})).data == value
        async with Client(mcp_transport(app, token, "http://localhost/bare")) as client:
            assert (await client.call_tool("owner", {"user_id": subject}, raise_on_error=False)).is_error
            assert len(calls) == len(names)


@then("only the explicitly personal tool is accessible on the organization server")
async def organization_defaults(context: Context) -> None:
    from fastmcp import Client
    from fastmcp.server.auth import require_scopes
    from features.test_helpers import get_current_scenario_context
    from archipy.adapters.keycloak.mcp import create_keycloak_mcp, mcp_auth

    scenario = get_current_scenario_context(context)
    config = scenario.adapter.configs.model_copy(deep=True)
    config.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "orders-api"
    config.TOKEN_VALIDATION.REQUIRE_ORGANIZATION = True
    app = AppUtils.create_fastapi_app(BaseConfig())
    server = create_keycloak_mcp(app, config, "/organizations")
    assert config.TOKEN_VALIDATION.REQUIRE_ORGANIZATION
    calls = []

    async def read() -> str:
        calls.append(True)
        return "ok"

    server.tool(name="personal", auth=[require_scopes("openid"), mcp_auth(require_organization=False)])(read)
    server.tool(name="default_policy", auth=mcp_auth())(read)
    server.tool(name="scope_only", auth=require_scopes("openid"))(read)
    server.tool(name="missing_scope", auth=[require_scopes("orders.write"), mcp_auth(require_organization=False)])(read)
    server.tool(name="unguarded")(read)
    async with app.router.lifespan_context(app):
        async with Client(mcp_transport(app, scenario.get("mcp_token"), "http://localhost/organizations")) as client:
            assert [tool.name for tool in await client.list_tools()] == ["personal"]
            for name in ("default_policy", "scope_only", "missing_scope", "unguarded"):
                assert (await client.call_tool(name, raise_on_error=False)).is_error
            assert not calls
            assert (await client.call_tool("personal")).data == "ok"


@then("removing the reader role denies fresh tokens while the original token retains its role")
async def role_freshness(context: Context) -> None:
    from fastmcp import Client
    from features.test_helpers import get_current_scenario_context
    from archipy.adapters.keycloak.mcp import create_keycloak_mcp, mcp_auth

    scenario = get_current_scenario_context(context)
    adapter = scenario.adapter
    config = adapter.configs.model_copy(deep=True)
    config.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "orders-api"
    app = AppUtils.create_fastapi_app(BaseConfig())
    server = create_keycloak_mcp(app, config)
    calls = []

    @server.tool(auth=mcp_auth(required_roles=frozenset({"auth-reader"})))
    async def read() -> str:
        calls.append(True)
        return "ok"

    adapter.remove_realm_role(scenario.get("user_id_orguser"), "auth-reader")
    fresh = adapter._openid_adapter.token(username="orguser", password="pass123", scope="openid")["access_token"]
    async with app.router.lifespan_context(app):
        async with Client(mcp_transport(app, fresh, "http://localhost/mcp")) as client:
            assert not await client.list_tools()
            assert (await client.call_tool("read", raise_on_error=False)).is_error
            assert not calls
        async with Client(mcp_transport(app, scenario.get("mcp_token"), "http://localhost/mcp")) as client:
            assert (await client.call_tool("read")).data == "ok"


@given('the profile UMA grant is "{grant}"')
def configure_profile_grant(context: Context, grant: str) -> None:
    from features.test_helpers import get_current_scenario_context

    scenario = get_current_scenario_context(context)
    if grant == "enabled":
        subject = scenario.get("user_id_orguser")
        scenario.adapter.assign_realm_role(subject, "profile-access")
        context.add_cleanup(scenario.adapter.remove_realm_role, subject, "profile-access")


@given("the MCP client includes the profiles.read scope")
def include_profile_scope(context: Context) -> None:
    from features.test_helpers import get_current_scenario_context

    adapter = get_current_scenario_context(context).adapter
    admin = adapter.admin_adapter
    client_id = adapter.get_client_id(adapter.configs.CLIENT_ID)
    scope_id = admin.create_client_scope(
        {"name": "profiles.read", "protocol": "openid-connect", "attributes": {"include.in.token.scope": "true"}},
    )
    context.add_cleanup(admin.delete_client_scope, scope_id)
    admin.add_client_default_client_scope(client_id, scope_id, {})


@then('the profile components allow "{access}" access')
async def verify_profile_access(context: Context, access: str) -> None:
    from fastmcp import Client
    from features.test_helpers import get_current_scenario_context
    from archipy.adapters.keycloak.mcp import create_keycloak_mcp, mcp_auth
    from archipy.models.dtos.keycloak import KeycloakGuardPolicyDTO

    scenario = get_current_scenario_context(context)
    config = scenario.adapter.configs.model_copy(deep=True)
    config.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "orders-api"
    app = AppUtils.create_fastapi_app(BaseConfig())
    users = create_keycloak_mcp(app, config, "/mcp/user")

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

    from mcp import MCPError

    guard = mcp_auth(**profile_policy, resource_type="users", resource_type_param="user_uuid")
    calls = []

    @users.resource("profiles://users/{user_uuid}", auth=guard)
    async def profile_resource(user_uuid: str) -> str:
        calls.append(user_uuid)
        return user_uuid

    @users.prompt(auth=guard)
    async def profile_prompt(user_uuid: str) -> str:
        calls.append(user_uuid)
        return user_uuid

    @users.resource("profiles://private/info")
    async def unguarded() -> str:
        calls.append("resource")
        return "unexpected"

    @users.prompt()
    async def unguarded_prompt() -> str:
        calls.append("prompt")
        return "unexpected"

    subject = str(scenario.get("user_id_orguser"))
    other = "44444444-4444-4444-8444-444444444444"
    transport = mcp_transport(app, scenario.get("mcp_token"), "http://localhost/mcp/user")
    async with app.router.lifespan_context(app), Client(transport) as client:
        names = {tool.name for tool in await client.list_tools()}
        assert names == (set() if access == "none" else {"profile_owner"}), names
        assert not await client.list_resources()
        assert len(await client.list_resource_templates()) == int(access != "none")
        assert len(await client.list_prompts()) == int(access != "none")

        async def denied(request):
            try:
                await request
            except MCPError:
                return
            raise AssertionError("Expected denial")

        await denied(client.read_resource("profiles://private/info"))
        await denied(client.get_prompt("unguarded_prompt"))
        assert not calls
        for target, allowed in ((subject, access != "none"), (other, access == "any"), ("", False)):
            result = await client.call_tool("profile_owner", {"user_uuid": target}, raise_on_error=False)
            if allowed:
                assert not result.is_error and result.data == target
            else:
                assert result.is_error

            calls.clear()
            prompt = client.get_prompt("profile_prompt", {"user_uuid": target})
            uri = f"profiles://users/{target}"
            if allowed:
                assert (await prompt).messages[0].content.text == target
                assert (await client.read_resource(uri))[0].text == target
                assert calls == [target, target]
            else:
                await denied(prompt)
                await denied(client.read_resource(uri))
                assert not calls


@then("transformed MCP components enforce subject checks and deny unguarded proxies")
async def verify_transform_guards(context: Context) -> None:
    from mcp import MCPError
    from fastmcp import Client
    from fastmcp.experimental.transforms.code_mode import CodeMode
    from fastmcp.server.transforms import Namespace, PromptsAsTools, ResourcesAsTools, ToolTransform, Visibility
    from fastmcp.server.transforms.search import RegexSearchTransform
    from fastmcp.tools.tool_transform import ToolTransformConfig
    from features.test_helpers import get_current_scenario_context
    from archipy.adapters.keycloak.mcp import create_keycloak_mcp, mcp_auth
    from archipy.adapters.keycloak.auth import get_authenticated_actor_and_owner

    scenario = get_current_scenario_context(context)
    config = scenario.adapter.configs.model_copy(deep=True)
    config.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "orders-api"
    subject = str(scenario.get("user_id_orguser"))
    app = AppUtils.create_fastapi_app(BaseConfig())
    guard = mcp_auth(resource_type="users", resource_type_param="user_uuid")
    calls = []

    async def profile(user_uuid: str) -> str:
        actor, owner = get_authenticated_actor_and_owner()
        calls.append((actor.id, str(owner.owner_uuid), user_uuid))
        return user_uuid

    api = create_keycloak_mcp(app, config, "/api")
    api.tool(auth=guard)(profile)
    api.tool(name="hidden", auth=guard)(profile)
    api.resource("profiles://users/{user_uuid}", auth=guard)(profile)
    api.prompt(auth=guard)(profile)
    api.add_transform(Visibility(False, names={"hidden"}))
    api.add_transform(ToolTransform({"profile": ToolTransformConfig(name="lookup")}))
    api.add_transform(Namespace("v1"))

    proxies = create_keycloak_mcp(app, config, "/proxy")
    proxies.resource("profiles://users/{user_uuid}", auth=guard)(profile)
    proxies.prompt(auth=guard)(profile)
    proxies.add_transform(ResourcesAsTools(proxies))
    proxies.add_transform(PromptsAsTools(proxies))
    for path, transform in (("/search", RegexSearchTransform()), ("/code", CodeMode())):
        server = create_keycloak_mcp(app, config, path)
        server.tool(auth=guard)(profile)
        server.add_transform(transform)

    def connect(path: str):
        return Client(mcp_transport(app, scenario.get("mcp_token"), f"http://localhost/{path}"))

    own = {"user_uuid": subject}
    foreign = {"user_uuid": "44444444-4444-4444-8444-444444444444"}
    async with app.router.lifespan_context(app):
        async with connect("api") as client:
            assert {tool.name for tool in await client.list_tools()} == {"v1_lookup"}
            assert (await client.call_tool("v1_lookup", own)).data == subject
            assert (await client.read_resource(f"profiles://v1/users/{subject}"))[0].text == subject
            assert (await client.get_prompt("v1_profile", own)).messages[0].content.text == subject
            for name in ("profile", "v1_hidden", "v1_profile"):
                assert (await client.call_tool(name, own, raise_on_error=False)).is_error
            assert (await client.call_tool("v1_lookup", foreign, raise_on_error=False)).is_error
            for request in (
                client.read_resource(f"profiles://v1/users/{foreign['user_uuid']}"),
                client.get_prompt("v1_profile", foreign),
            ):
                try:
                    await request
                except MCPError:
                    continue
                raise AssertionError("Foreign target accepted")
            assert calls == [(subject, subject, subject)] * 3

        calls.clear()
        for path, requests in {
            "proxy": {"list_resources": {}, "list_prompts": {}, "read_resource": {"uri": f"profiles://users/{subject}"}, "get_prompt": {"name": "profile", "arguments": own}},
            "search": {"search_tools": {"query": "profile"}, "call_tool": {"name": "profile", "arguments": own}},
            "code": {"execute": {"code": "1 + 1"}},
        }.items():
            async with connect(path) as client:
                assert not await client.list_tools()
                for name, arguments in requests.items():
                    assert (await client.call_tool(name, arguments, raise_on_error=False)).is_error
                assert not calls
