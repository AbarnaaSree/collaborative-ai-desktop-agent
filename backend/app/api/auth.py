
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import create_access_token
from app.schemas.user import (
    UserRegistrationRequest,
    UserLoginRequest,
    UserResponse,
    TokenResponse,
    UserRegistrationAcknowledgement,
)
from app.services.user_service import (
    register_user,
    authenticate_user,
)
from app.core.dependencies import get_current_user
from app.models import User
from app.services.auth_rate_limit_service import (
    begin_login_attempt,
    consume_registration_rate_limit,
    finish_login_attempt,
)

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


@router.post(
    "/register",
    response_model=UserRegistrationAcknowledgement,
    status_code=status.HTTP_200_OK,
)
def register(
    request: Request,
    user_data: UserRegistrationRequest,
    db: Session = Depends(get_db),
):
    """Register a new platform user."""

    retry_after = consume_registration_rate_limit(
        db,
        request.client.host if request.client else None,
    )
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many registration requests. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    try:
        register_user(db, user_data)

    except ValueError:
        # Duplicate registration returns the same status and body as a newly
        # created account so the endpoint cannot be used as an email oracle.
        pass

    return UserRegistrationAcknowledgement(
        message=(
            "If an account was created, sign in with the submitted password. "
            "If an account already existed, use its existing password."
        )
    )


@router.post(
    "/login",
    response_model=TokenResponse,
)
def login(
    request: Request,
    login_data: UserLoginRequest,
    db: Session = Depends(get_db),
):
    """Authenticate a user and return a JWT access token."""

    client_ip = request.client.host if request.client else None
    reservation = begin_login_attempt(
        db,
        str(login_data.email),
        client_ip or "unknown",
    )
    if reservation.retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please try again later.",
            headers={"Retry-After": str(reservation.retry_after)},
        )

    user = authenticate_user(db, login_data)
    user_id = user.id if user is not None else None
    finish_login_attempt(
        db,
        reservation.reservation_uid,
        succeeded=user is not None,
    )

    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(
        subject=str(user_id),
    )

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
    )
@router.get(
    "/me",
    response_model=UserResponse,
)
def get_me(
    current_user: User = Depends(get_current_user),
):
    """Return the currently authenticated user's details."""

    return current_user
