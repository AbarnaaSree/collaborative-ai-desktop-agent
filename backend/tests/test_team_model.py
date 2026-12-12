
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import User, Team, TeamMember
import pytest

from app.services.team_service import (
    validate_team_member_role,
    normalize_team_role,
)
from app.services.team_service import (
    can_view_team_resource,
    can_control_team_resource,
    can_manage_team_members,
)
from app.services.team_service import (
    add_team_member,
    update_team_member_role,
    remove_team_member,
)

def test_create_team_and_add_member():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)

    TestSession = sessionmaker(bind=engine)

    with TestSession() as db:
        user = User(
            email="team@example.com",
            full_name="Team Owner",
            hashed_password="test_hashed_password",
        )

        db.add(user)
        db.flush()

        team = Team(
            name="Development Team",
            description="AI Agent Development",
            created_by=user.id,
        )

        db.add(team)
        db.flush()

        membership = TeamMember(
            team_id=team.id,
            user_id=user.id,
            role="owner",
        )

        db.add(membership)
        db.commit()

        db.refresh(team)

        assert team.id is not None
        assert team.name == "Development Team"
        assert len(team.members) == 1
        assert team.members[0].role == "owner"
        assert team.members[0].user_id == user.id

        assert membership.team.name == "Development Team"

    engine.dispose()

@pytest.mark.parametrize(
    "role",
    ["admin", "controller", "viewer", "member"],
)
def test_valid_team_roles(role):
    validate_team_member_role(role)


@pytest.mark.parametrize(
    "role",
    ["superadmin", "guest", "owner", "", "invalid"],
)
def test_invalid_team_roles_are_rejected(role):
    import pytest

    with pytest.raises(ValueError, match="Invalid team member role"):
        validate_team_member_role(role)


def test_legacy_member_role_normalizes_to_controller():
    assert normalize_team_role("member") == "controller"


def test_viewer_role_remains_viewer():
    assert normalize_team_role("viewer") == "viewer"


def test_team_role_permissions():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)

    TestSession = sessionmaker(bind=engine)

    with TestSession() as db:
        owner = User(
            email="owner@test.com",
            full_name="Owner",
            hashed_password="test",
        )
        admin = User(
            email="admin@test.com",
            full_name="Admin",
            hashed_password="test",
        )
        controller = User(
            email="controller@test.com",
            full_name="Controller",
            hashed_password="test",
        )
        viewer = User(
            email="viewer@test.com",
            full_name="Viewer",
            hashed_password="test",
        )
        outsider = User(
            email="outsider@test.com",
            full_name="Outsider",
            hashed_password="test",
        )

        db.add_all([owner, admin, controller, viewer, outsider])
        db.flush()

        team = Team(
            name="Permission Test Team",
            created_by=owner.id,
        )
        db.add(team)
        db.flush()

        db.add_all([
            TeamMember(team_id=team.id, user_id=owner.id, role="owner"),
            TeamMember(team_id=team.id, user_id=admin.id, role="admin"),
            TeamMember(team_id=team.id, user_id=controller.id, role="controller"),
            TeamMember(team_id=team.id, user_id=viewer.id, role="viewer"),
        ])
        db.commit()

        assert can_view_team_resource(db, team.id, owner.id)
        assert can_control_team_resource(db, team.id, owner.id)
        assert can_manage_team_members(db, team.id, owner.id)

        assert can_view_team_resource(db, team.id, admin.id)
        assert can_control_team_resource(db, team.id, admin.id)
        assert can_manage_team_members(db, team.id, admin.id)

        assert can_view_team_resource(db, team.id, controller.id)
        assert can_control_team_resource(db, team.id, controller.id)
        assert not can_manage_team_members(db, team.id, controller.id)

        assert can_view_team_resource(db, team.id, viewer.id)
        assert not can_control_team_resource(db, team.id, viewer.id)
        assert not can_manage_team_members(db, team.id, viewer.id)

        assert not can_view_team_resource(db, team.id, outsider.id)
        assert not can_control_team_resource(db, team.id, outsider.id)
        assert not can_manage_team_members(db, team.id, outsider.id)

    engine.dispose()


def test_owner_role_cannot_be_changed_or_removed():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine)

    with TestSession() as db:
        owner = User(
            email="protected-owner@test.com",
            full_name="Owner",
            hashed_password="test",
        )
        db.add(owner)
        db.flush()

        team = Team(
            name="Protected Team",
            created_by=owner.id,
        )
        db.add(team)
        db.flush()

        db.add(TeamMember(
            team_id=team.id,
            user_id=owner.id,
            role="owner",
        ))
        db.commit()

        with pytest.raises(ValueError):
            update_team_member_role(
                db, team.id, owner.id, "admin"
            )

        with pytest.raises(ValueError):
            remove_team_member(
                db, team.id, owner.id
            )

        membership = db.query(TeamMember).filter_by(
            team_id=team.id,
            user_id=owner.id,
        ).one()

        assert membership.role == "owner"

    engine.dispose()


def test_service_rejects_invalid_role_updates():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine)

    with TestSession() as db:
        with pytest.raises(ValueError, match="Invalid team member role"):
            update_team_member_role(
                db, 1, 2, "superadmin"
            )

    engine.dispose()


def test_service_rejects_invalid_role_when_adding_member():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine)

    with TestSession() as db:
        with pytest.raises(ValueError, match="Invalid team member role"):
            add_team_member(
                db, 1, 2, "superadmin"
            )

    engine.dispose()

