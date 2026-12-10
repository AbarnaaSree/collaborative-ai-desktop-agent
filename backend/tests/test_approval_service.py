
import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import (
    User,
    Team,
    TeamMember,
    AgentShare,
    AgentCommand,
    Notification,
    ApprovalRequest,
)
from app.schemas.agent import AgentRegistrationRequest
from app.services.agent_service import register_agent
from app.services.approval_service import (
    create_approval_request,
    approve_approval_request,
    reject_approval_request,
)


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


def create_test_user(db, email):
    user = User(
        email=email,
        full_name="Approval Test User",
        hashed_password="test-password-hash",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def create_test_agent(db, owner, team_id=None):
    agent_data = AgentRegistrationRequest(
        name="Approval Test Agent",
        hostname="APPROVAL-TEST-PC",
        operating_system="Windows 11",
        agent_version="1.0.0",
        team_id=team_id,
    )

    agent, _ = register_agent(
        db=db,
        agent_data=agent_data,
        registered_by=owner.id,
    )

    return agent


def create_view_approval_request(db, agent, requester):
    share = AgentShare(
        agent_id=agent.id,
        shared_with_user_id=requester.id,
        granted_by_user_id=agent.registered_by,
        permission="view",
    )

    db.add(share)
    db.commit()

    return create_approval_request(
        db=db,
        agent_id=agent.id,
        requested_by_user_id=requester.id,
        action_type="stop_process",
        action_payload={
            "pid": 4321,
            "create_time": 123456.0,
            "process_name": "test-process.exe",
        },
        reason="Process is not responding",
    )


def test_owner_approves_request_and_creates_pending_command(db_session):
    owner = create_test_user(
        db_session, "approval-owner@example.com"
    )
    viewer = create_test_user(
        db_session, "approval-viewer@example.com"
    )

    agent = create_test_agent(db_session, owner)
    approval = create_view_approval_request(
        db_session, agent, viewer
    )

    result = approve_approval_request(
        db=db_session,
        approval_uid=approval.approval_uid,
        approver_user_id=owner.id,
        decision_reason="Approved after review",
    )

    assert result.status == "approved"
    assert result.approver_user_id == owner.id
    assert result.decision_reason == "Approved after review"
    assert result.command_id is not None

    command = db_session.get(
        AgentCommand, result.command_id
    )

    assert command is not None
    assert command.agent_id == agent.id
    assert command.requested_by_user_id == viewer.id
    assert command.command_type == "stop_process"
    assert command.target_pid == 4321
    assert command.status == "pending"
    requester_notification = db_session.query(Notification).filter_by(
        user_id=viewer.id,
        event_type="approval_approved",
    ).one()

    assert requester_notification.title == "Approval Request Approved"


def test_rejected_request_does_not_create_command(db_session):
    owner = create_test_user(
        db_session, "reject-owner@example.com"
    )
    viewer = create_test_user(
        db_session, "reject-viewer@example.com"
    )

    agent = create_test_agent(db_session, owner)
    approval = create_view_approval_request(
        db_session, agent, viewer
    )

    result = reject_approval_request(
        db=db_session,
        approval_uid=approval.approval_uid,
        approver_user_id=owner.id,
        decision_reason="Process termination not justified",
    )

    assert result.status == "rejected"
    assert result.command_id is None

    commands = (
        db_session.query(AgentCommand)
        .filter(AgentCommand.agent_id == agent.id)
        .all()
    )

    assert commands == []
    requester_notification = db_session.query(Notification).filter_by(
        user_id=viewer.id,
        event_type="approval_rejected",
    ).one()

    assert requester_notification.title == "Approval Request Rejected"


def test_second_approval_attempt_is_rejected(db_session):
    owner = create_test_user(
        db_session, "duplicate-owner@example.com"
    )
    viewer = create_test_user(
        db_session, "duplicate-viewer@example.com"
    )

    agent = create_test_agent(db_session, owner)
    approval = create_view_approval_request(
        db_session, agent, viewer
    )

    approve_approval_request(
        db=db_session,
        approval_uid=approval.approval_uid,
        approver_user_id=owner.id,
    )

    with pytest.raises(ValueError):
        approve_approval_request(
            db=db_session,
            approval_uid=approval.approval_uid,
            approver_user_id=owner.id,
        )

    commands = (
        db_session.query(AgentCommand)
        .filter(AgentCommand.agent_id == agent.id)
        .all()
    )

    assert len(commands) == 1


def test_unrelated_user_cannot_approve_request(db_session):
    owner = create_test_user(
        db_session, "unauthorized-owner@example.com"
    )
    viewer = create_test_user(
        db_session, "unauthorized-viewer@example.com"
    )
    outsider = create_test_user(
        db_session, "unauthorized-outsider@example.com"
    )

    agent = create_test_agent(db_session, owner)
    approval = create_view_approval_request(
        db_session, agent, viewer
    )

    with pytest.raises(PermissionError):
        approve_approval_request(
            db=db_session,
            approval_uid=approval.approval_uid,
            approver_user_id=outsider.id,
        )

    db_session.refresh(approval)

    assert approval.status == "pending"

    assert db_session.query(AgentCommand).count() == 0


def test_team_admin_can_approve_request(db_session):
    owner = create_test_user(
        db_session, "team-approval-owner@example.com"
    )
    admin = create_test_user(
        db_session, "team-approval-admin@example.com"
    )
    viewer = create_test_user(
        db_session, "team-approval-viewer@example.com"
    )

    team = Team(
        name="Approval Test Team",
        description="Team approval test",
        created_by=owner.id,
    )
    db_session.add(team)
    db_session.commit()
    db_session.refresh(team)

    for user, role in [
        (owner, "owner"),
        (admin, "admin"),
        (viewer, "viewer"),
    ]:
        db_session.add(
            TeamMember(
                team_id=team.id,
                user_id=user.id,
                role=role,
            )
        )

    db_session.commit()

    agent = create_test_agent(
        db_session, owner, team_id=team.id
    )

    approval = create_approval_request(
        db=db_session,
        agent_id=agent.id,
        requested_by_user_id=viewer.id,
        action_type="stop_process",
        action_payload={
            "pid": 4321,
            "create_time": 123456.0,
            "process_name": "test-process.exe",
        },
        reason="Please review this process",
    )

    result = approve_approval_request(
        db=db_session,
        approval_uid=approval.approval_uid,
        approver_user_id=admin.id,
    )

    assert result.status == "approved"
    assert result.approver_user_id == admin.id
    assert result.command_id is not None
    assert db_session.query(Notification).filter_by(
        user_id=owner.id,
        event_type="approval_requested",
    ).count() == 1

    assert db_session.query(Notification).filter_by(
        user_id=admin.id,
        event_type="approval_requested",
    ).count() == 1

    assert db_session.query(Notification).filter_by(
        user_id=viewer.id,
        event_type="approval_requested",
    ).count() == 0


def test_team_controller_cannot_approve_request(db_session):
    owner = create_test_user(
        db_session, "team-controller-owner@example.com"
    )
    controller = create_test_user(
        db_session, "team-controller-user@example.com"
    )
    viewer = create_test_user(
        db_session, "team-controller-viewer@example.com"
    )

    team = Team(
        name="Controller Permission Team",
        description="Controller approval test",
        created_by=owner.id,
    )
    db_session.add(team)
    db_session.commit()
    db_session.refresh(team)

    for user, role in [
        (owner, "owner"),
        (controller, "controller"),
        (viewer, "viewer"),
    ]:
        db_session.add(
            TeamMember(
                team_id=team.id,
                user_id=user.id,
                role=role,
            )
        )

    db_session.commit()

    agent = create_test_agent(
        db_session, owner, team_id=team.id
    )

    approval = create_approval_request(
        db=db_session,
        agent_id=agent.id,
        requested_by_user_id=viewer.id,
        action_type="stop_process",
        action_payload={
            "pid": 4321,
            "create_time": 123456.0,
            "process_name": "test-process.exe",
        },
        reason="Please review this process",
    )

    with pytest.raises(PermissionError):
        approve_approval_request(
            db=db_session,
            approval_uid=approval.approval_uid,
            approver_user_id=controller.id,
        )

    db_session.refresh(approval)

    assert approval.status == "pending"
    assert db_session.query(AgentCommand).count() == 0
