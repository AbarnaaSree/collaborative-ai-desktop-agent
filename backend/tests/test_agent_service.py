
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.models.notification import Notification

from app.core.database import Base
from app.core.security import verify_agent_token
from app.models import (
    User,
    Team,
    TeamMember,
    Agent,
    AgentShare,
)
from app.schemas.agent import AgentRegistrationRequest
from app.services.agent_service import (
    mark_stale_agents_offline,
    record_agent_heartbeat,
    register_agent,
    get_user_agents,
)
from datetime import datetime, timedelta, timezone

from app.core.config import settings
from app.models.activity_log import ActivityLog
from app.services.agent_access_service import (
    get_agent_access_level,
    can_view_agent,
    can_control_agent,
)
from app.services.activity_log_service import create_activity_log

@pytest.fixture
def db_session():
    """Create an isolated in-memory database for each test."""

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


def create_test_user(db, email):
    """Create a test user."""

    user = User(
        email=email,
        full_name="Test User",
        hashed_password="test-password-hash",
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return user

def create_test_agent(db, owner, team_id=None):
    """Create a test agent owned by a user."""

    agent_data = AgentRegistrationRequest(
        name="Permission Test Agent",
        hostname="PERMISSION-TEST-PC",
        operating_system="Windows 11",
        agent_version="1.0.0",
        team_id=team_id,
    )

    agent, _ = register_agent(
        db,
        agent_data,
        registered_by=owner.id,
    )

    return agent

def test_register_personal_agent(db_session):
    """Test registering an agent without a team."""

    user = create_test_user(
        db_session,
        "personal@example.com",
    )

    agent_data = AgentRegistrationRequest(
        name="Personal Desktop",
        hostname="DESKTOP-001",
        operating_system="Windows 11",
        agent_version="1.0.0",
    )

    agent, agent_token = register_agent(
        db_session,
        agent_data,
        registered_by=user.id,
    )

    assert agent.id is not None
    assert agent.agent_uid is not None
    assert agent.name == "Personal Desktop"
    assert agent.team_id is None
    assert agent.registered_by == user.id
    assert agent.status == "offline"

    # Verify the generated agent authentication token
    assert agent_token
    assert agent.agent_token_hash is not None
    assert agent_token != agent.agent_token_hash
    assert verify_agent_token(
        agent_token,
        agent.agent_token_hash,
    )


def test_register_agent_with_team(db_session):
    """Test registering an agent for a team owner."""

    user = create_test_user(
        db_session,
        "team@example.com",
    )

    team = Team(
        name="Development Team",
        description="Test team",
        created_by=user.id,
    )

    db_session.add(team)
    db_session.commit()
    db_session.refresh(team)

    membership = TeamMember(
        team_id=team.id,
        user_id=user.id,
        role="owner",
    )

    db_session.add(membership)
    db_session.commit()

    agent_data = AgentRegistrationRequest(
        name="Team Desktop",
        hostname="TEAM-PC-001",
        operating_system="Windows 11",
        agent_version="1.0.0",
        team_id=team.id,
    )

    agent, agent_token = register_agent(
        db_session,
        agent_data,
        registered_by=user.id,
    )

    assert agent.id is not None
    assert agent.team_id == team.id
    assert agent.registered_by == user.id

    assert agent_token
    assert verify_agent_token(
        agent_token,
        agent.agent_token_hash,
    )


def test_reject_agent_registration_for_non_member(db_session):
    """Reject registration when the user is not a team member."""

    user = create_test_user(
        db_session,
        "outsider@example.com",
    )

    team = Team(
        name="Private Team",
        description="Restricted team",
        created_by=user.id,
    )

    db_session.add(team)
    db_session.commit()
    db_session.refresh(team)

    another_user = create_test_user(
        db_session,
        "owner@example.com",
    )

    team.created_by = another_user.id
    db_session.commit()

    agent_data = AgentRegistrationRequest(
        name="Unauthorized Desktop",
        hostname="UNKNOWN-PC",
        operating_system="Windows 11",
        agent_version="1.0.0",
        team_id=team.id,
    )

    with pytest.raises(
        ValueError,
        match="You do not have permission to register an agent for this team",
    ):
        register_agent(
            db_session,
            agent_data,
            registered_by=user.id,
        )

    assert db_session.query(Agent).count() == 0


def test_record_agent_heartbeat_marks_agent_online(db_session):
    """Test that a heartbeat updates the timestamp and agent status."""

    user = create_test_user(
        db_session,
        "heartbeat@example.com",
    )

    agent_data = AgentRegistrationRequest(
        name="Heartbeat Desktop",
        hostname="HEARTBEAT-PC",
        operating_system="Windows 11",
        agent_version="1.0.0",
    )

    agent, _ = register_agent(
        db_session,
        agent_data,
        registered_by=user.id,
    )

    assert agent.status == "offline"
    assert agent.last_heartbeat is None

    updated_agent = record_agent_heartbeat(
        db_session,
        agent,
    )

    assert updated_agent.status == "online"
    assert updated_agent.last_heartbeat is not None


def test_mark_stale_agents_offline(db_session):
    """Test that only agents with expired heartbeats are marked offline."""

    user = create_test_user(
        db_session,
        "monitoring@example.com",
    )

    def create_agent(name):
        agent_data = AgentRegistrationRequest(
            name=name,
            hostname=f"{name}-PC",
            operating_system="Windows 11",
            agent_version="1.0.0",
        )

        agent, _ = register_agent(
            db_session,
            agent_data,
            registered_by=user.id,
        )

        return agent

    stale_agent = create_agent("Stale Agent")
    active_agent = create_agent("Active Agent")
    new_agent = create_agent("New Agent")

    now = datetime.now(timezone.utc)

    stale_agent.status = "online"
    stale_agent.last_heartbeat = now - timedelta(
        seconds=settings.AGENT_HEARTBEAT_TIMEOUT_SECONDS + 10
    )

    active_agent.status = "online"
    active_agent.last_heartbeat = now

    # New agents without a heartbeat must remain offline.
    assert new_agent.status == "offline"
    assert new_agent.last_heartbeat is None

    db_session.commit()

    marked_count = mark_stale_agents_offline(db_session)


    db_session.refresh(stale_agent)
    db_session.refresh(active_agent)
    db_session.refresh(new_agent)

    assert marked_count == 1
    assert stale_agent.status == "offline"
    assert active_agent.status == "online"
    assert new_agent.status == "offline"

    # Verify exactly one connection-lost activity was created.
    lost_activities = (
        db_session.query(ActivityLog)
        .filter_by(
            agent_id=stale_agent.id,
            event_type="agent_connection_lost",
        )
        .count()
    )

    assert lost_activities == 1
    # Verify the agent owner receives one offline notification.
    offline_notifications = (
        db_session.query(Notification)
        .filter_by(
            user_id=user.id,
            agent_id=stale_agent.id,
            event_type="agent_connection_lost",
        )
        .count()
    )

    assert offline_notifications == 1

    # Run the offline monitor again.
    # Already-offline agents should not generate duplicate alerts.
    second_count = mark_stale_agents_offline(db_session)

    assert second_count == 0

    lost_activities_after_second_run = (
        db_session.query(ActivityLog)
        .filter_by(
            agent_id=stale_agent.id,
            event_type="agent_connection_lost",
        )
        .count()
    )

    assert lost_activities_after_second_run == 1
    # Repeated offline checks must not create duplicate notifications.
    offline_notifications_after_second_run = (
        db_session.query(Notification)
        .filter_by(
            user_id=user.id,
            agent_id=stale_agent.id,
            event_type="agent_connection_lost",
        )
        .count()
    )

    assert offline_notifications_after_second_run == 1

def test_get_user_agents_includes_team_agents_for_members(db_session):
    """Team members can see shared agents, but outsiders cannot."""

    owner = create_test_user(db_session, "team-owner@example.com")
    member = create_test_user(db_session, "team-member@example.com")
    outsider = create_test_user(db_session, "team-outsider@example.com")

    team = Team(
        name="Shared Agent Team",
        description="Team visibility test",
        created_by=owner.id,
    )
    db_session.add(team)
    db_session.commit()
    db_session.refresh(team)

    db_session.add_all([
        TeamMember(
            team_id=team.id,
            user_id=owner.id,
            role="owner",
        ),
        TeamMember(
            team_id=team.id,
            user_id=member.id,
            role="member",
        ),
    ])
    db_session.commit()

    agent_data = AgentRegistrationRequest(
        name="Shared Desktop",
        hostname="SHARED-PC",
        operating_system="Windows 11",
        agent_version="1.0.0",
        team_id=team.id,
    )

    agent, _ = register_agent(
        db_session,
        agent_data,
        registered_by=owner.id,
    )

    member_agents = get_user_agents(db_session, member.id)
    outsider_agents = get_user_agents(db_session, outsider.id)

    assert any(item.id == agent.id for item in member_agents)
    assert all(item.id != agent.id for item in outsider_agents)


def test_personal_agent_owner_has_control_access(db_session):
    owner = create_test_user(db_session, "access-owner@example.com")
    agent = create_test_agent(db_session, owner)

    assert get_agent_access_level(db_session, agent, owner.id) == "control"
    assert can_view_agent(db_session, agent, owner.id)
    assert can_control_agent(db_session, agent, owner.id)


def test_individually_shared_view_permission(db_session):
    owner = create_test_user(db_session, "share-view-owner@example.com")
    viewer = create_test_user(db_session, "share-view-user@example.com")
    agent = create_test_agent(db_session, owner)

    db_session.add(
        AgentShare(
            agent_id=agent.id,
            shared_with_user_id=viewer.id,
            granted_by_user_id=owner.id,
            permission="view",
        )
    )
    db_session.commit()

    assert get_agent_access_level(db_session, agent, viewer.id) == "view"
    assert can_view_agent(db_session, agent, viewer.id)
    assert not can_control_agent(db_session, agent, viewer.id)


def test_individually_shared_control_permission(db_session):
    owner = create_test_user(db_session, "share-control-owner@example.com")
    controller = create_test_user(db_session, "share-control-user@example.com")
    agent = create_test_agent(db_session, owner)

    db_session.add(
        AgentShare(
            agent_id=agent.id,
            shared_with_user_id=controller.id,
            granted_by_user_id=owner.id,
            permission="control",
        )
    )
    db_session.commit()

    assert get_agent_access_level(db_session, agent, controller.id) == "control"
    assert can_view_agent(db_session, agent, controller.id)
    assert can_control_agent(db_session, agent, controller.id)


def test_team_viewer_with_individual_control_gets_control(db_session):
    owner = create_test_user(db_session, "team-share-owner@example.com")
    viewer = create_test_user(db_session, "team-share-viewer@example.com")

    team = Team(
        name="Access Test Team",
        description="Permission test",
        created_by=owner.id,
    )
    db_session.add(team)
    db_session.commit()
    db_session.refresh(team)

    db_session.add_all([
        TeamMember(team_id=team.id, user_id=owner.id, role="owner"),
        TeamMember(team_id=team.id, user_id=viewer.id, role="viewer"),
    ])
    db_session.commit()

    agent = create_test_agent(db_session, owner, team.id)

    db_session.add(
        AgentShare(
            agent_id=agent.id,
            shared_with_user_id=viewer.id,
            granted_by_user_id=owner.id,
            permission="control",
        )
    )
    db_session.commit()

    assert get_agent_access_level(db_session, agent, viewer.id) == "control"
    assert can_control_agent(db_session, agent, viewer.id)


def test_team_controller_keeps_control_with_individual_view(db_session):
    owner = create_test_user(db_session, "team-controller-owner@example.com")
    controller = create_test_user(
        db_session,
        "team-controller-user@example.com",
    )

    team = Team(
        name="Controller Access Team",
        description="Permission test",
        created_by=owner.id,
    )
    db_session.add(team)
    db_session.commit()
    db_session.refresh(team)

    db_session.add_all([
        TeamMember(team_id=team.id, user_id=owner.id, role="owner"),
        TeamMember(
            team_id=team.id,
            user_id=controller.id,
            role="controller",
        ),
    ])
    db_session.commit()

    agent = create_test_agent(db_session, owner, team.id)

    db_session.add(
        AgentShare(
            agent_id=agent.id,
            shared_with_user_id=controller.id,
            granted_by_user_id=owner.id,
            permission="view",
        )
    )
    db_session.commit()

    assert get_agent_access_level(db_session, agent, controller.id) == "control"
    assert can_control_agent(db_session, agent, controller.id)


def test_unshared_outsider_has_no_access(db_session):
    owner = create_test_user(db_session, "outsider-owner@example.com")
    outsider = create_test_user(db_session, "outsider-user@example.com")
    agent = create_test_agent(db_session, owner)

    assert get_agent_access_level(db_session, agent, outsider.id) == "none"
    assert not can_view_agent(db_session, agent, outsider.id)
    assert not can_control_agent(db_session, agent, outsider.id)

def test_agent_notifications_reach_only_authorized_users(db_session):
    owner = create_test_user(db_session, "notify-owner@example.com")
    viewer = create_test_user(db_session, "notify-viewer@example.com")
    controller = create_test_user(db_session, "notify-controller@example.com")
    shared_user = create_test_user(db_session, "notify-shared@example.com")
    outsider = create_test_user(db_session, "notify-outsider@example.com")

    team = Team(
        name="Notification Team",
        description="Notification access test",
        created_by=owner.id,
    )
    db_session.add(team)
    db_session.commit()
    db_session.refresh(team)

    memberships = [
        TeamMember(
            team_id=team.id,
            user_id=owner.id,
            role="owner",
        ),
        TeamMember(
            team_id=team.id,
            user_id=viewer.id,
            role="viewer",
        ),
        TeamMember(
            team_id=team.id,
            user_id=controller.id,
            role="member",
        ),
    ]

    db_session.add_all(memberships)
    db_session.commit()

    agent = create_test_agent(
        db_session,
        owner,
        team_id=team.id,
    )

    db_session.add(
        AgentShare(
            agent_id=agent.id,
            shared_with_user_id=shared_user.id,
            granted_by_user_id=owner.id,
            permission="view",
        )
    )
    db_session.commit()

    create_activity_log(
        db=db_session,
        agent_id=agent.id,
        event_type="resource_threshold_warning",
        message="CPU usage exceeded the threshold",
    )

    notifications = (
        db_session.query(Notification)
        .filter_by(
            agent_id=agent.id,
            event_type="resource_threshold_warning",
        )
        .all()
    )

    recipient_ids = [item.user_id for item in notifications]

    expected_ids = {
        owner.id,
        viewer.id,
        controller.id,
        shared_user.id,
    }

    assert len(recipient_ids) == 4
    assert set(recipient_ids) == expected_ids
    assert len(recipient_ids) == len(set(recipient_ids))
    assert outsider.id not in recipient_ids
