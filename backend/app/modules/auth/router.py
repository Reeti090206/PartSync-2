from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.auth import service
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.auth.schemas import TokenResponse, UserLoginRequest, UserProfile, UserRegisterRequest

router = APIRouter(tags=["Authentication"])


@router.post(
    "/api/auth/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user under an existing organization",
)
@router.post(
    "/api/v1/auth/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user under an existing organization (v1)",
)
def register(
    payload: UserRegisterRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    user, token = service.register_user(db, payload)
    return TokenResponse(
        access_token=token,
        user=UserProfile.model_validate(user),
    )


@router.post(
    "/api/auth/login",
    response_model=TokenResponse,
    summary="Authenticate user and issue JWT access token",
)
@router.post(
    "/api/v1/auth/login",
    response_model=TokenResponse,
    summary="Authenticate user and issue JWT access token (v1)",
)
def login(
    payload: UserLoginRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    user, token = service.authenticate_user(db, payload)
    return TokenResponse(
        access_token=token,
        user=UserProfile.model_validate(user),
    )


@router.get(
    "/api/auth/me",
    response_model=UserProfile,
    summary="Get current authenticated user profile",
)
@router.get(
    "/api/v1/auth/me",
    response_model=UserProfile,
    summary="Get current authenticated user profile (v1)",
)
def get_me(current_user: User = Depends(get_current_user)) -> UserProfile:
    return UserProfile.model_validate(current_user)
