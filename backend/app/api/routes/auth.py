"""간단 로그인 API. 아이디·비밀번호로 가입하고, 로그인하면 토큰을 받아 Authorization 헤더로 보냅니다."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from app.api.deps import bearer_scheme, get_auth_store, get_current_user
from app.services.auth_store import AuthStore, User, UsernameTaken

router = APIRouter(prefix="/auth", tags=["auth"])

Auth = Annotated[AuthStore, Depends(get_auth_store)]
CurrentUser = Annotated[User, Depends(get_current_user)]


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=20, pattern=r"^[A-Za-z0-9_]+$",
                          description="아이디. 영문·숫자·밑줄 3~20자")
    password: str = Field(min_length=8, max_length=64, description="비밀번호 8~64자")


def _user_json(user: User) -> dict[str, Any]:
    return {"user_id": user.user_id, "username": user.username, "created_at": user.created_at}


@router.post("/signup", status_code=201)
def signup(body: Credentials, store: Auth) -> dict[str, Any]:
    """가입하고 바로 로그인 상태로 토큰을 돌려줍니다."""
    try:
        user = store.create_user(body.username, body.password)
    except UsernameTaken:
        raise HTTPException(409, "이미 쓰고 있는 아이디예요. 다른 아이디를 골라 주세요.") from None
    return {"user": _user_json(user), "token": store.create_session(user)}


@router.post("/login")
def login(body: Credentials, store: Auth) -> dict[str, Any]:
    user = store.authenticate(body.username, body.password)
    if user is None:
        raise HTTPException(401, "아이디 또는 비밀번호가 맞지 않아요.")
    return {"user": _user_json(user), "token": store.create_session(user)}


@router.post("/logout", status_code=204)
def logout(
    _: CurrentUser,
    store: Auth,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> Response:
    store.delete_session(credentials.credentials)
    return Response(status_code=204)


@router.get("/me")
def me(user: CurrentUser) -> dict[str, Any]:
    return _user_json(user)
