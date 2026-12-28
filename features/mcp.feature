Feature: FastAPI MCP integration

  Scenario: MCP is disabled by default
    Then the default ArchiPy application has no MCP endpoint

  Scenario: Native MCP routing rejects duplicate paths
    Then FastAPI refuses a second MCP server on the same path

  Scenario: FastAPI without the MCP extra
    Then FastAPI works without FastMCP until MCP is enabled
