
import secrets

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import User
from app.schemas.user import UserRegistrationRequest, UserLoginRequest
from app.core.security import hash_password, verify_password


# Spend the same password-hash work for unknown/inactive accounts as for
# password verification against an active account.
_DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


def register_user(
    db: Session,
    user_data: UserRegistrationRequest,
) -> User:
    """Register a new platform user."""

    email = str(user_data.email).lower()
    hashed_password = hash_password(user_data.password)

    # Attempt the insert in both the new-account and duplicate-account cases.
    # This avoids an existence-check fast path and also makes the database's
    # unique constraint authoritative when requests race.
    user = User(
        email=email,
        full_name=user_data.full_name,
        hashed_password=hashed_password,
    )

    db.add(user)

    try:
        db.commit()
        db.refresh(user)

    except IntegrityError:
        db.rollback()
        raise ValueError("Email is already registered")

    return user


def authenticate_user(
    db: Session,
    login_data: UserLoginRequest,
) -> User | None:
    """Authenticate a user using email and password."""

    email = str(login_data.email).lower()

    # Find the user by email
    user = db.scalar(
        select(User).where(User.email == email)
    )

    # Reject invalid credentials or inactive accounts. Perform a real password
    # hash verification on these paths too, reducing account-existence timing
    # differences while keeping the public error response generic.
    if not user or not user.is_active:
        verify_password(login_data.password, _DUMMY_PASSWORD_HASH)
        return None

    if not verify_password(
        login_data.password,
        user.hashed_password,
    ):
        return None

    return user
