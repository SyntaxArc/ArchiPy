@needs-keycloak
Feature: FastAPI MCP integration

  Scenario: MCP is disabled by default
    Then the default ArchiPy application has no MCP endpoint

  Scenario: Keycloak protects discovery and invocation
    Given a keycloak auth realm with a client
    And I create a user with username "orguser" and password "pass123" using sync adapter
    When Keycloak issues an MCP token with "personal" ownership and "direct" delegation
    Then MCP accepts only current Keycloak tokens for the configured issuer and audience

  Scenario Outline: An application chooses which tools to expose on <path>
    Given a keycloak auth realm with a client
    And I create a user with username "orguser" and password "pass123" using sync adapter
    When Keycloak issues an MCP token with "personal" ownership and "direct" delegation
    Then the MCP client on "<path>" can call "<allowed>" but cannot call "<excluded>"

    Examples:
      | path         | allowed | excluded |
      | /tools/v1    | read    | history  |
      | /history/mcp | history | read     |

  Scenario: Keycloak requires an explicit audience
    Then MCP authentication rejects a missing Keycloak audience

  Scenario: Native MCP routing rejects duplicate paths
    Then FastAPI refuses a second MCP server on the same path

  Scenario: FastAPI without the MCP extra
    Then FastAPI works without FastMCP until MCP is enabled

  Scenario Outline: MCP resolves owner <owner> and actor <actor> through <delegation>
    Given a keycloak auth realm with a client
    And I enable organization of realm named "auth-realm"
    And I create a user with username "orguser" and password "pass123" using sync adapter
    And user "orguser" belongs to 1 organizations with organization IDs enabled in UserInfo
    When Keycloak issues an MCP token with "<selection>" ownership and "<delegation>" delegation
    Then the MCP identity tool returns the "<owner>" owner and "<actor>" actor
    And the keycloak auth context is cleared

    Examples:
      | selection | delegation | owner        | actor  |
      | personal  | direct     | USER         | USER   |
      | personal  | user       | USER         | USER   |
      | personal  | client     | USER         | CLIENT |
      | selected  | direct     | ORGANIZATION | USER   |
      | selected  | user       | ORGANIZATION | USER   |
      | selected  | client     | ORGANIZATION | CLIENT |
