"""Exercise the public FastAPI application and MCP transport."""

from behave import then
from behave.runner import Context

from archipy.configs.base_config import BaseConfig
from archipy.helpers.utils.app_utils import AppUtils


@then("the default ArchiPy application has no MCP endpoint")
def default_mcp(context: Context) -> None:
    from fastapi.testclient import TestClient

    config = BaseConfig()
    with TestClient(AppUtils.create_fastapi_app(config)) as client:
        assert client.post("/mcp").status_code == 404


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
