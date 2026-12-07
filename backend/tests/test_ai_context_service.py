
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import (
    User,
    Agent,
    AgentSession,
    AgentMetric,
    ActivityLog,
    WebsiteMonitorIncident,
    Team,
    TeamMember,
    Notification,
)
from app.services.ai_context_service import build_user_ai_context


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()

    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def create_user(db, email):
    user = User(
        email=email,
        full_name="Test User",
        hashed_password="test-password-hash",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def create_agent(db, user, name, status="online", team_id=None):
    agent = Agent(
        name=name,
        hostname=f"{name}-HOST",
        operating_system="Windows 11",
        agent_version="1.0.0",
        status=status,
        registered_by=user.id,
        team_id=team_id,
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


def test_context_includes_agent_metrics_and_activity(db_session):
    user = create_user(db_session, "context@example.com")
    agent = create_agent(db_session, user, "Desktop Agent")

    metric = AgentMetric(
        agent_id=agent.id,
        cpu_usage=45.5,
        memory_usage=62.0,
        memory_total=16000,
        memory_available=6000,
        disk_usage=70.0,
        disk_total=500000,
        disk_free=150000,
        uptime_seconds=3600,
    )

    activity = ActivityLog(
        agent_id=agent.id,
        event_type="agent_connected",
        message="Agent connected successfully",
    )

    db_session.add_all([metric, activity])
    db_session.commit()

    context = build_user_ai_context(db_session, user)

    assert context["summary"]["total_visible_agents"] == 1
    assert context["summary"]["online_agents"] == 1

    agent_data = context["agents"][0]

    assert agent_data["name"] == "Desktop Agent"
    assert agent_data["latest_metrics"]["cpu_usage_percent"] == 45.5
    assert agent_data["latest_metrics"]["memory_usage_percent"] == 62.0
    assert agent_data["latest_metrics"]["disk_usage_percent"] == 70.0
    assert agent_data["metrics_freshness"] == "latest_available"

    assert len(agent_data["recent_activity"]) == 1
    assert (
        agent_data["recent_activity"][0]["event_type"]
        == "agent_connected"
    )


def test_context_includes_owned_sessions_and_open_incidents(db_session):
    user = create_user(db_session, "sessions@example.com")

    session = AgentSession(
        name="Website Availability Monitor",
        agent_type="website_monitor",
        owner_id=user.id,
        status="running",
    )

    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)

    incident = WebsiteMonitorIncident(
        session_id=session.id,
        url="https://example.com",
        status="open",
        detected_at=datetime.now(timezone.utc),
        last_failure_at=datetime.now(timezone.utc),
        failure_count=3,
    )

    db_session.add(incident)
    db_session.commit()

    context = build_user_ai_context(db_session, user)

    assert context["summary"]["total_owned_sessions"] == 1
    assert context["summary"]["running_sessions"] == 1
    assert context["summary"]["open_website_incidents"] == 1

    assert context["sessions"][0]["name"] == "Website Availability Monitor"
    assert context["sessions"][0]["status"] == "running"

    assert context["open_website_incidents"][0]["url"] == (
        "https://example.com"
    )
    assert context["open_website_incidents"][0]["failure_count"] == 3


def test_context_does_not_expose_another_users_data(db_session):
    user_one = create_user(db_session, "user-one@example.com")
    user_two = create_user(db_session, "user-two@example.com")

    agent_one = create_agent(
        db_session,
        user_one,
        "User One Agent",
    )

    agent_two = create_agent(
        db_session,
        user_two,
        "User Two Agent",
    )

    session_one = AgentSession(
        name="User One Session",
        agent_type="website_monitor",
        owner_id=user_one.id,
        agent_id=agent_one.id,
        status="running",
    )

    session_two = AgentSession(
        name="User Two Session",
        agent_type="website_monitor",
        owner_id=user_two.id,
        agent_id=agent_two.id,
        status="running",
    )

    db_session.add_all([session_one, session_two])
    db_session.commit()

    context_one = build_user_ai_context(db_session, user_one)
    context_two = build_user_ai_context(db_session, user_two)

    assert [a["name"] for a in context_one["agents"]] == [
        "User One Agent"
    ]
    assert [s["name"] for s in context_one["sessions"]] == [
        "User One Session"
    ]

    assert [a["name"] for a in context_two["agents"]] == [
        "User Two Agent"
    ]
    assert [s["name"] for s in context_two["sessions"]] == [
        "User Two Session"
    ]


def test_context_includes_team_shared_agents(db_session):
    owner = create_user(db_session, "team-owner@example.com")
    member = create_user(db_session, "team-member@example.com")

    team = Team(
        name="Shared Team",
        description="Test team",
        created_by=owner.id,
    )
    db_session.add(team)
    db_session.commit()
    db_session.refresh(team)

    membership = TeamMember(
        team_id=team.id,
        user_id=member.id,
        role="member",
    )
    db_session.add(membership)
    db_session.commit()

    shared_agent = create_agent(
        db_session,
        owner,
        "Shared Desktop",
        status="online",
        team_id=team.id,
    )

    context = build_user_ai_context(db_session, member)

    assert context["summary"]["total_visible_agents"] == 1
    assert context["agents"][0]["name"] == "Shared Desktop"

    # The shared agent does not make the owner's session visible.
    assert context["sessions"] == []
    assert context["open_website_incidents"] == []

def test_offline_agent_metrics_are_marked_historical(db_session):
    user = create_user(db_session, "offline@example.com")
    agent = create_agent(
        db_session,
        user,
        "Offline Desktop",
        status="offline",
    )

    metric = AgentMetric(
        agent_id=agent.id,
        cpu_usage=68.7,
        memory_usage=84.1,
        memory_total=16000,
        memory_available=2500,
        disk_usage=97.2,
        disk_total=500000,
        disk_free=14000,
        uptime_seconds=3600,
    )

    db_session.add(metric)
    db_session.commit()

    context = build_user_ai_context(db_session, user)

    assert context["agents"][0]["metrics_freshness"] == "historical"


def test_agent_without_metrics_is_marked_unavailable(db_session):
    user = create_user(db_session, "no-metrics@example.com")
    create_agent(db_session, user, "New Desktop")

    context = build_user_ai_context(db_session, user)

    assert context["agents"][0]["latest_metrics"] is None
    assert context["agents"][0]["metrics_freshness"] == "unavailable"


def test_multiple_agents_have_independent_metrics_freshness(db_session):
    """Track freshness independently for each visible agent."""

    user = create_user(db_session, "multiple-agents@example.com")

    online_agent = create_agent(
        db_session, user, "Online Desktop", status="online"
    )
    offline_agent = create_agent(
        db_session, user, "Offline Desktop", status="offline"
    )
    new_agent = create_agent(
        db_session, user, "New Desktop", status="online"
    )

    db_session.add_all([
        AgentMetric(
            agent_id=online_agent.id,
            cpu_usage=45.0,
            memory_usage=60.0,
            memory_total=16000,
            memory_available=6400,
            disk_usage=70.0,
            disk_total=500000,
            disk_free=150000,
            uptime_seconds=3600,
        ),
        AgentMetric(
            agent_id=offline_agent.id,
            cpu_usage=80.0,
            memory_usage=85.0,
            memory_total=16000,
            memory_available=2400,
            disk_usage=90.0,
            disk_total=500000,
            disk_free=50000,
            uptime_seconds=7200,
        ),
    ])
    db_session.commit()

    context = build_user_ai_context(db_session, user)

    freshness_by_name = {
        agent["name"]: agent["metrics_freshness"]
        for agent in context["agents"]
    }

    assert freshness_by_name == {
        "Online Desktop": "latest_available",
        "Offline Desktop": "historical",
        "New Desktop": "unavailable",
    }

    assert context["summary"]["total_visible_agents"] == 3

def test_context_includes_only_current_users_notifications(db_session):
    user_one = create_user(db_session, "notify-one@example.com")
    user_two = create_user(db_session, "notify-two@example.com")

    db_session.add_all([
        Notification(
            user_id=user_one.id,
            event_type="agent_connection_lost",
            title="Agent Offline",
            message="Desktop Agent disconnected",
            is_read=False,
        ),
        Notification(
            user_id=user_one.id,
            event_type="resource_threshold_warning",
            title="Resource Alert",
            message="CPU usage is high",
            is_read=True,
        ),
        Notification(
            user_id=user_two.id,
            event_type="agent_connection_lost",
            title="Private Alert",
            message="Another user's notification",
            is_read=False,
        ),
    ])
    db_session.commit()

    context = build_user_ai_context(db_session, user_one)

    assert context["summary"]["unread_notifications"] == 1
    assert len(context["notifications"]) == 2

    assert {
        item["title"] for item in context["notifications"]
    } == {"Agent Offline", "Resource Alert"}

    assert all(
        item["title"] != "Private Alert"
        for item in context["notifications"]
    )