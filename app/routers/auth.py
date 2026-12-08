from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import LoginIn, TokenOut
from app.security import (
    authenticate,
    clear_auth_cookie,
    create_access_token,
    current_user,
    safe_next_url,
    set_auth_cookie,
)
from app.templating import templates

router = APIRouter()


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/", user=Depends(current_user)):
    if user is not None:
        return RedirectResponse(safe_next_url(next), status_code=status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(request, "login.html", {"next": safe_next_url(next), "error": None})


@router.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    next: str = Form("/"),
    db: Session = Depends(get_db),
):
    user = authenticate(db, username.strip(), password)
    if user is None:
        return templates.TemplateResponse(
            request,
            "login.html",
            {"next": safe_next_url(next), "error": "아이디 또는 비밀번호가 맞지 않습니다."},
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    response = RedirectResponse(safe_next_url(next), status_code=status.HTTP_303_SEE_OTHER)
    set_auth_cookie(response, create_access_token(user.username))
    return response


@router.post("/logout")
def logout():
    response = RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)
    clear_auth_cookie(response)
    return response


@router.post("/api/auth/login", response_model=TokenOut)
def api_login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = authenticate(db, body.username.strip(), body.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "아이디 또는 비밀번호가 맞지 않습니다")
    token = create_access_token(user.username)
    set_auth_cookie(response, token)
    return TokenOut(access_token=token)


@router.post("/api/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def api_logout(response: Response):
    clear_auth_cookie(response)
