"""Read-only MCP resources backed by permission-checked API routes."""
import json
from mcp_server.backend import get


def register_resources(mcp):
    @mcp.resource("agents://list")
    def agents_list() -> str: return json.dumps(get("/dashboard/agents"), default=str)
    @mcp.resource("agents://{agent_id}/details")
    def agent_details(agent_id: int) -> str: return json.dumps(get(f"/dashboard/overview/{agent_id}"), default=str)
    @mcp.resource("agents://{agent_id}/metrics")
    def agent_metrics(agent_id: int) -> str: return json.dumps(get(f"/dashboard/metrics-history/{agent_id}"), default=str)
    @mcp.resource("agents://{agent_id}/capabilities")
    def agent_capabilities(agent_id: int) -> str: return json.dumps(get(f"/agents/{agent_id}/capabilities"), default=str)
    @mcp.resource("sessions://list")
    def sessions_list() -> str: return json.dumps(get("/sessions"), default=str)
    @mcp.resource("sessions://{session_id}/details")
    def session_details(session_id: str) -> str: return json.dumps(get(f"/sessions/{session_id}"), default=str)
    @mcp.resource("sessions://{session_id}/logs")
    def session_logs(session_id: str) -> str: return json.dumps(get(f"/sessions/{session_id}/logs"), default=str)
    @mcp.resource("monitoring://overview")
    def monitoring_overview() -> str: return json.dumps(get("/dashboard/agents"), default=str)
    @mcp.resource("monitoring://websites")
    def monitoring_websites() -> str:
        result = []
        for session in get("/sessions"):
            if session.get("agent_type") == "website_monitor":
                checks = get(f"/sessions/{session['session_uid']}/history")
                result.append({**session, "latest_check": checks[0] if checks else None})
        return json.dumps(result, default=str)
    @mcp.resource("monitoring://incidents")
    def monitoring_incidents() -> str:
        incidents = []
        for session in get("/sessions"):
            if session.get("agent_type") == "website_monitor":
                try:
                    incidents.extend(get(f"/sessions/{session['session_uid']}/incidents"))
                except Exception:
                    # Sessions whose access or state changed during enumeration are omitted.
                    continue
        return json.dumps(incidents, default=str)
    @mcp.resource("notifications://unread")
    def notifications_unread() -> str: return json.dumps(get("/notifications", {"unread_only":True}), default=str)
    @mcp.resource("capabilities://registry")
    def capabilities_registry() -> str: return json.dumps(get("/capabilities/registry"), default=str)
