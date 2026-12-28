"""Exercise the public FastAPI application and MCP transport."""

from behave import then, when
from behave.runner import Context

from archipy.configs.base_config import BaseConfig
from archipy.helpers.utils.app_utils import AppUtils


@then("the default ArchiPy application has no MCP endpoint")
def default_mcp(context: Context) -> None:
    from fastapi.testclient import TestClient

    config = BaseConfig()
    with TestClient(AppUtils.create_fastapi_app(config)) as client:
        assert client.post("/mcp").status_code == 404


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


def _transport(app, token: str, url: str):
    import httpx2
    from fastmcp.client.transports import StreamableHttpTransport

    def factory(**kwargs):
        return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), **kwargs)

    return StreamableHttpTransport(url, auth=token, httpx_client_factory=factory)


async def _exercise_client(app, token: str, calls: list[int]) -> None:
    from fastmcp import Client

    async with app.router.lifespan_context(app):
        async with Client(_transport(app, token, "http://localhost/admin/mcp")) as admin:
            assert await admin.list_tools() == []
            result = await admin.call_tool("write", {"order_id": 1}, raise_on_error=False)
            assert result.is_error
        transport = _transport(app, token, "http://localhost/tools/v1")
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


@then("FastAPI refuses a second MCP server on the same path")
def duplicate_mcp(context: Context) -> None:
    app = AppUtils.create_fastapi_app(BaseConfig())
    app.mcp("/tools")
    try:
        app.mcp("/tools")
    except ValueError as exc:
        assert "/tools" in str(exc)
        return
    raise AssertionError("Duplicate MCP path was accepted")


@then("FastAPI works without FastMCP until MCP is enabled")
def missing_extra(context: Context) -> None:
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from archipy.configs.base_config import BaseConfig
from archipy.helpers.utils.app_utils import AppUtils

config = BaseConfig()
AppUtils.create_fastapi_app(config)
assert "fastmcp" not in sys.modules
sys.modules["fastmcp"] = None
try:
    AppUtils.create_fastapi_app(config).mcp()
except RuntimeError as exc:
    assert "fastapi[mcp]" in str(exc)
else:
    raise AssertionError("MCP startup succeeded without FastMCP")
""",
        ],
        check=True,
        timeout=10,
    )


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
        client, "mcp-audience", KeycloakOidcAudienceMapperConfigDTO(included_custom_audience="orders-api"),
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


@then('the MCP identity tool returns the "{owner}" owner and "{actor}" actor')
async def identity_tool(context: Context, owner: str, actor: str) -> None:
    from features.test_helpers import get_current_scenario_context
    from archipy.adapters.keycloak.auth import get_authenticated_actor_and_owner
    from archipy.adapters.keycloak.mcp import KeycloakMCPVerifier
    from fastmcp.server.auth import require_scopes
    from fastmcp import Client

    scenario = get_current_scenario_context(context)
    config = BaseConfig()
    kc = scenario.adapter.configs.model_copy(deep=True)
    kc.TOKEN_VALIDATION.EXPECTED_AUDIENCE = "orders-api"

    app = AppUtils.create_fastapi_app(config)
    server = app.mcp(auth=KeycloakMCPVerifier(kc))

    @server.tool(auth=require_scopes("openid"))
    async def identity() -> list[str]:
        acting, resource = get_authenticated_actor_and_owner()
        return [resource.type.value, acting.type.value, str(resource.owner_uuid), acting.id]

    async with app.router.lifespan_context(app):
        async with Client(_transport(app, scenario.get("mcp_token"), "http://localhost/mcp")) as client:
            result = await client.call_tool("identity")
            assert result.data == [owner, actor, *scenario.get("mcp_ids")], result.data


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
        async with Client(_transport(app, scenario.get("mcp_token"), f"http://localhost{path}")) as client:
            assert [tool.name for tool in await client.list_tools()] == [allowed]
            denied = await client.call_tool(excluded, {"order_id": 1}, raise_on_error=False)
            assert denied.is_error and not calls
            result = await client.call_tool(allowed, {"order_id": 2})
            assert result.data == 2 and calls == [2]
