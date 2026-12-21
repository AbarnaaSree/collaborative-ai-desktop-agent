"""collab-agent command line interface."""
from __future__ import annotations

import json
import sys
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from cli.api import APIError, BackendClient
from cli.config import backend_url, clear_token, get_token, set_backend_url, set_token

app = typer.Typer(help="Manage your Collaborative AI Desktop Agent platform.", no_args_is_help=True)
auth = typer.Typer(no_args_is_help=True)
agents = typer.Typer(no_args_is_help=True)
sessions = typer.Typer(no_args_is_help=True)
monitoring = typer.Typer(no_args_is_help=True)
capabilities = typer.Typer(no_args_is_help=True)
notifications = typer.Typer(no_args_is_help=True)
teams = typer.Typer(no_args_is_help=True)
approvals = typer.Typer(no_args_is_help=True)
for name, group in [("auth",auth),("agents",agents),("sessions",sessions),("monitoring",monitoring),("capabilities",capabilities),("notifications",notifications),("teams",teams),("approvals",approvals)]: app.add_typer(group, name=name)
console = Console()
stderr_console = Console(stderr=True)


def call(fn):
    try:
        return fn()
    except APIError as exc:
        stderr_console.print(f"[red]Error ({exc.status_code}): {exc}[/red]")
        raise typer.Exit(3 if exc.status_code == 401 else 2)


def show(value):
    if isinstance(value, list) and value and isinstance(value[0], dict):
        table = Table()
        keys = list(value[0].keys())[:7]
        for key in keys: table.add_column(str(key).replace("_", " ").title(), overflow="fold")
        for row in value:
            table.add_row(*(str(row.get(k, "")) for k in keys))
        console.print(table)
    else:
        console.print_json(json.dumps(value, default=str, ensure_ascii=False))


@auth.command("login")
def login(url: Optional[str] = typer.Option(None, "--url", help="Backend base URL")):
    if url:
        try:
            set_backend_url(url)
        except ValueError as exc:
            stderr_console.print(f"[red]{exc}[/red]")
            raise typer.Exit(2)
    email = typer.prompt("Email")
    password = typer.prompt("Password", hide_input=True)
    client = BackendClient()
    result = call(lambda: client.post("/auth/login", json={"email": email, "password": password}, allow_unauthenticated=True))
    try:
        set_token(result["access_token"])
    except RuntimeError as exc:
        stderr_console.print(f"[red]{exc}[/red]")
        raise typer.Exit(2)
    console.print(f"Logged in to {backend_url()} as {email}.")


@auth.command("logout")
def logout(): clear_token(); console.print("Credentials removed.")


@auth.command("status")
def auth_status():
    if not get_token(): console.print("Not logged in. Run 'collab-agent auth login'.", style="red"); raise typer.Exit(3)
    user = call(lambda: BackendClient().get("/auth/me"))
    console.print(f"Authenticated as {user.get('email', 'current user')} ({backend_url()}).")


@agents.command("list")
def agent_list(): show(call(lambda: BackendClient().get("/dashboard/agents")))

@agents.command("get")
def agent_get(agent_id: int): show(call(lambda: BackendClient().get(f"/dashboard/overview/{agent_id}")))

@agents.command("status")
def agent_status(): show(call(lambda: BackendClient().get("/dashboard/agents")))

@agents.command("capabilities")
def agent_capabilities(agent_id: int): show(call(lambda: BackendClient().get(f"/agents/{agent_id}/capabilities")))

@sessions.command("list")
def session_list(): show(call(lambda: BackendClient().get("/sessions")))

@sessions.command("get")
def session_get(session_id: str): show(call(lambda: BackendClient().get(f"/sessions/{session_id}")))

@sessions.command("logs")
def session_logs(session_id: str, limit: int = typer.Option(100, min=1, max=500)): show(call(lambda: BackendClient().get(f"/sessions/{session_id}/logs", params={"limit": limit})))

@sessions.command("report")
def session_report(session_id: str): show(call(lambda: BackendClient().get(f"/sessions/{session_id}/report")))

@sessions.command("create")
def session_create(agent_type: str = typer.Option(...), name: str = typer.Option(...), task_config: str = typer.Option("{}", "--task-config", help="JSON object matching the selected session type"), agent_id: Optional[int] = typer.Option(None), team_id: Optional[int] = typer.Option(None)):
    try:
        config = json.loads(task_config)
        if not isinstance(config, dict): raise ValueError
    except ValueError:
        stderr_console.print("[red]--task-config must be a JSON object[/red]")
        raise typer.Exit(2)
    body = {"agent_id":agent_id,"agent_type":agent_type,"name":name,"task_config":config,"team_id":team_id}
    show(call(lambda: BackendClient().post("/sessions", json=body)))

def session_action(action: str, session_id: str): show(call(lambda: BackendClient().post(f"/sessions/{session_id}/{action}")))
@sessions.command("pause")
def session_pause(session_id: str): session_action("pause", session_id)
@sessions.command("resume")
def session_resume(session_id: str): session_action("resume", session_id)
@sessions.command("stop")
def session_stop(session_id: str, yes: bool = typer.Option(False, "--yes", "-y")):
    if not yes: typer.confirm("Stop this session?", abort=True)
    session_action("stop", session_id)

@monitoring.command("status")
def monitor_status(): show(call(lambda: BackendClient().get("/dashboard/agents")))
@monitoring.command("metrics")
def monitor_metrics(agent_id: int): show(call(lambda: BackendClient().get(f"/dashboard/metrics-history/{agent_id}")))
@monitoring.command("websites")
def monitor_websites():
    client = BackendClient()
    def collect():
        result = []
        for session in client.get("/sessions"):
            if session.get("agent_type") == "website_monitor":
                checks = client.get(f"/sessions/{session['session_uid']}/history")
                result.append({**session, "latest_check": checks[0] if checks else None})
        return result
    show(call(collect))
@monitoring.command("incidents")
def monitor_incidents(session_id: Optional[str] = typer.Option(None, "--session-id")):
    client = BackendClient()
    if session_id:
        show(call(lambda: client.get(f"/sessions/{session_id}/incidents")))
    else:
        def collect():
            output = []
            for item in client.get("/sessions"):
                if item.get("agent_type") == "website_monitor":
                    output.extend(client.get(f"/sessions/{item['session_uid']}/incidents"))
            return output
        show(call(collect))
@capabilities.command("list")
def capability_list(): show(call(lambda: BackendClient().get("/capabilities/registry")))
@capabilities.command("agent")
def capability_agent(agent_id: int): show(call(lambda: BackendClient().get(f"/agents/{agent_id}/capabilities")))
@notifications.command("list")
def notification_list(limit: int = typer.Option(50, min=1, max=100)): show(call(lambda: BackendClient().get("/notifications", params={"limit":limit})))
@notifications.command("unread")
def notification_unread(): show(call(lambda: BackendClient().get("/notifications", params={"unread_only":"true"})))
@notifications.command("count")
def notification_count(): show(call(lambda: BackendClient().get("/notifications/unread-count")))
@teams.command("list")
def team_list(): show(call(lambda: BackendClient().get("/teams")))
@teams.command("members")
def team_members(team_id: int): show(call(lambda: BackendClient().get(f"/teams/{team_id}/members")))
@approvals.command("inbox")
def approval_inbox(): show(call(lambda: BackendClient().get("/approvals/inbox")))
@approvals.command("mine")
def approval_mine(): show(call(lambda: BackendClient().get("/approvals/mine")))
def decide(approval_id: str, action: str, yes: bool, reason: str):
    if not yes: typer.confirm(f"{action.title()} approval {approval_id}?", abort=True)
    show(call(lambda: BackendClient().post(f"/approvals/{approval_id}/{action}", json={"decision_reason":reason or None})))
@approvals.command("approve")
def approval_approve(approval_id: str, yes: bool = typer.Option(False,"--yes","-y"), reason: str = typer.Option("", "--reason")): decide(approval_id,"approve",yes,reason)
@approvals.command("reject")
def approval_reject(approval_id: str, yes: bool = typer.Option(False,"--yes","-y"), reason: str = typer.Option("", "--reason")): decide(approval_id,"reject",yes,reason)

def main(): app()
if __name__ == "__main__": main()
