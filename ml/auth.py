"""Who is asking: sessions, API keys and the workspace each request acts on.

A request reaches a workspace in one of three ways:
1. A signed-in person (``Authorization: Bearer <session token>``) names the workspace with the
   ``X-Workspace-Id`` header and must be a member of it.
2. A workspace API key (``X-API-Key: etk_...`` or ``Authorization: Bearer etk_...``) acts on the
   workspace it was made in, with member rights (add, import, correct; never people or keys).
3. The old single shared key (``EXPENSE_API_KEY``), kept so existing single-user installs keep
   working, acts as the owner of the pre-accounts workspace only.

"No such workspace" and "not yours" get the same 404, so workspace ids can't be probed.
"""

from __future__ import annotations

import hmac
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ml.accounts import (
    API_KEY_PREFIX,
    LEGACY_WORKSPACE_ID,
    ROLE_RANK,
    ControlPlane,
    User,
    Workspace,
)
from ml.config import get_settings

_bearer = HTTPBearer(auto_error=False)
_planes: dict[Path, ControlPlane] = {}
_planes_lock = threading.Lock()


def get_control_plane() -> ControlPlane:
    """One control plane per database file (tests point each test at a fresh file)."""
    path = get_settings().control_db_path
    with _planes_lock:
        plane = _planes.get(path)
        if plane is None:
            plane = ControlPlane(path)
            plane.ensure_legacy_workspace()
            _planes[path] = plane
        return plane


def reset_control_planes() -> None:
    with _planes_lock:
        _planes.clear()


@dataclass(frozen=True)
class Principal:
    workspace: Workspace
    role: str
    via: str  # "session" | "api_key" | "legacy_key"
    user: Optional[User] = None

    @property
    def ws(self) -> str:
        return self.workspace.id


def _session_user(token: str) -> Optional[User]:
    return get_control_plane().user_for_session(token)


def require_user(creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer)) -> User:
    if creds is None or creds.scheme.lower() != "bearer" or creds.credentials.startswith(API_KEY_PREFIX):
        raise HTTPException(status_code=401, detail="Sign in first")
    user = _session_user(creds.credentials)
    if user is None:
        raise HTTPException(status_code=401, detail="Session expired or invalid")
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Platform admins only")
    return user


def member_role(user: User, workspace_id: str, at_least: str = "viewer") -> tuple[Workspace, str]:
    control = get_control_plane()
    workspace = control.get_workspace(workspace_id)
    role = control.role_in(user, workspace_id) if workspace else None
    if workspace is None or role is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    _check(workspace, role, at_least)
    return workspace, role


def _check(workspace: Workspace, role: str, at_least: str) -> None:
    if workspace.suspended:
        raise HTTPException(status_code=403, detail="This workspace is suspended")
    if ROLE_RANK.get(role, -1) < ROLE_RANK[at_least]:
        raise HTTPException(status_code=403, detail=f"Only a {at_least} or above can do this")


def _from_key(raw: str, at_least: str) -> Principal:
    control = get_control_plane()
    if raw.startswith(API_KEY_PREFIX):
        ws_id = control.workspace_for_api_key(raw)
        workspace = control.get_workspace(ws_id) if ws_id else None
        if workspace is None:
            raise HTTPException(401, "Invalid or revoked API key", headers={"WWW-Authenticate": "ApiKey"})
        _check(workspace, "member", at_least)
        return Principal(workspace=workspace, role="member", via="api_key")
    legacy = get_settings().api_key
    if legacy and hmac.compare_digest(raw.encode(), legacy.encode()):
        workspace = control.get_workspace(LEGACY_WORKSPACE_ID)
        assert workspace is not None  # created when the control plane starts
        _check(workspace, "owner", at_least)
        return Principal(workspace=workspace, role="owner", via="legacy_key")
    raise HTTPException(401, "Invalid or missing API key", headers={"WWW-Authenticate": "ApiKey"})


def workspace_access(at_least: str = "viewer") -> Callable[..., Principal]:
    """FastAPI dependency: the workspace this request acts on, refusing roles below ``at_least``."""

    def dependency(
        x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
        x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-Id"),
        creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    ) -> Principal:
        if x_api_key:
            return _from_key(x_api_key, at_least)
        if creds is not None and creds.scheme.lower() == "bearer":
            if creds.credentials.startswith(API_KEY_PREFIX):
                return _from_key(creds.credentials, at_least)
            user = _session_user(creds.credentials)
            if user is None:
                raise HTTPException(401, "Session expired or invalid")
            if not x_workspace_id:
                raise HTTPException(422, "Say which workspace with the X-Workspace-Id header")
            workspace, role = member_role(user, x_workspace_id, at_least)
            return Principal(workspace=workspace, role=role, via="session", user=user)
        raise HTTPException(401, "Sign in or send an API key", headers={"WWW-Authenticate": "Bearer"})

    return dependency


can_read = workspace_access("viewer")
can_write = workspace_access("member")
can_own = workspace_access("owner")


def optional_access() -> Callable[..., Optional[Principal]]:
    """Like can_read, but anonymous callers get None (for public endpoints that personalise)."""
    inner = workspace_access("viewer")

    def dependency(
        x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
        x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-Id"),
        creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    ) -> Optional[Principal]:
        if not x_api_key and creds is None:
            return None
        return inner(x_api_key=x_api_key, x_workspace_id=x_workspace_id, creds=creds)

    return dependency


maybe_read = optional_access()
