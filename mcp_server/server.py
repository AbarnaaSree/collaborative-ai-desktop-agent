"""STDIO MCP server entry point."""
from mcp.server.fastmcp import FastMCP
from mcp_server.resources import register_resources
from mcp_server.tools import register_tools


def create_server():
    server = FastMCP("collab-agent")
    register_tools(server)
    register_resources(server)
    return server


mcp = create_server()

if __name__ == "__main__":
    mcp.run(transport="stdio")
