"""MCP tool registration; business rules remain in authenticated backend APIs."""
from mcp_server.backend import get, post


def register_tools(mcp):
    @mcp.tool(description="List agents visible to the authenticated user.")
    def list_agents() -> list: return get("/dashboard/agents")

    @mcp.tool(description="Get details for an agent the user can access.")
    def get_agent_details(agent_id: int) -> dict: return get(f"/dashboard/overview/{agent_id}")

    @mcp.tool(description="Get current statuses for agents visible to the user.")
    def get_agent_status() -> list: return get("/dashboard/agents")

    @mcp.tool(description="List capabilities assigned to an accessible agent.")
    def get_agent_capabilities(agent_id: int) -> dict: return get(f"/agents/{agent_id}/capabilities")

    @mcp.tool(description="List sessions owned by the authenticated user.")
    def list_sessions() -> list: return get("/sessions")

    @mcp.tool(description="Get a session owned by the authenticated user.")
    def get_session_details(session_id: str) -> dict: return get(f"/sessions/{session_id}")

    @mcp.tool(description="Get logs for a session the user owns.")
    def get_session_logs(session_id: str, limit: int = 100) -> list:
        if not 1 <= limit <= 500: raise ValueError("limit must be between 1 and 500")
        return get(f"/sessions/{session_id}/logs", {"limit": limit})

    @mcp.tool(description="Get the execution report for a session the user owns.")
    def get_session_report(session_id: str) -> dict: return get(f"/sessions/{session_id}/report")

    @mcp.tool(description="Create a session under current-user authorization.")
    def create_session(name: str, agent_type: str, task_config: dict, agent_id: int | None = None, team_id: int | None = None) -> dict:
        if not name.strip() or not agent_type.strip(): raise ValueError("name and agent_type are required")
        return post("/sessions", {"name": name, "agent_type": agent_type, "task_config": task_config, "agent_id": agent_id, "team_id": team_id})

    for action in ("pause", "resume", "stop"):
        def register_action(action_name):
            @mcp.tool(name=f"{action_name}_session", description=f"{action_name.title()} a session after backend ownership and state checks.")
            def handler(session_id: str) -> dict: return post(f"/sessions/{session_id}/{action_name}")
        register_action(action)

    @mcp.tool(description="Get platform overview metrics for an accessible agent.")
    def get_system_metrics(agent_id: int | None = None) -> dict:
        if agent_id is not None: return get(f"/dashboard/overview/{agent_id}")
        return {"agents": [get(f"/dashboard/overview/{agent['id']}") for agent in get("/dashboard/agents")]}

    @mcp.tool(description="Get resource usage report for an accessible agent.")
    def get_agent_resource_report(agent_id: int) -> dict: return get(f"/dashboard/resource-report/{agent_id}")

    @mcp.tool(description="List sessions; website monitor sessions include their configured URL and status.")
    def get_website_monitor_status() -> list:
        result = []
        for session in get("/sessions"):
            if session.get("agent_type") == "website_monitor":
                checks = get(f"/sessions/{session['session_uid']}/history")
                result.append({**session, "latest_check": checks[0] if checks else None})
        return result

    @mcp.tool(description="Get incidents for a website monitor session the user owns.")
    def get_website_incidents(session_id: str, limit: int = 100) -> list:
        if not 1 <= limit <= 500: raise ValueError("limit must be between 1 and 500")
        return get(f"/sessions/{session_id}/incidents", {"limit": limit})

    @mcp.tool(description="List the capability registry.")
    def list_capabilities() -> list: return get("/capabilities/registry")

    @mcp.tool(description="List notifications belonging to the authenticated user.")
    def list_notifications(unread_only: bool = False, limit: int = 50) -> list:
        if not 1 <= limit <= 100: raise ValueError("limit must be between 1 and 100")
        return get("/notifications", {"unread_only": unread_only, "limit": limit})

    @mcp.tool(description="Get unread notification count for the authenticated user.")
    def get_unread_notification_count() -> dict: return get("/notifications/unread-count")

    @mcp.tool(description="List approval requests the authenticated user is authorized to approve.")
    def list_pending_approvals() -> list: return get("/approvals/inbox")

    @mcp.tool(description="Get approval details visible in the current user's inbox or submitted requests.")
    def get_approval_details(approval_id: str) -> dict:
        for path in ("/approvals/inbox", "/approvals/mine"):
            for item in get(path):
                if str(item.get("approval_uid")) == approval_id: return item
        raise LookupError("Approval not found or access denied")

    @mcp.tool(description="Submit a protected process-stop request for approval. This never stops a process directly.")
    def request_process_stop_approval(agent_id: int, pid: int, create_time: float, process_name: str, reason: str = "") -> dict:
        if pid <= 0 or create_time < 0 or not process_name.strip(): raise ValueError("valid pid, create_time, and process_name are required")
        return post(f"/approvals/agents/{agent_id}/stop-process", {"pid":pid,"create_time":create_time,"process_name":process_name,"reason":reason or None})
