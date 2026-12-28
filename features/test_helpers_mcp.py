"""Connect a FastMCP client to a FastAPI ASGI app in process."""


def mcp_transport(app, token: str, url: str):
    import httpx2
    from fastmcp.client.transports import StreamableHttpTransport

    def factory(**kwargs):
        return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), **kwargs)

    return StreamableHttpTransport(url, auth=token, httpx_client_factory=factory)
