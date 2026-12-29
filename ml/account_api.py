"""Account, workspace, people, API key and platform-admin endpoints.

Ported from LoanLens. Sign-in uses bearer session tokens (no cookies, so no cross-site request
forgery). One-time links travel after '#' in the web address, so they never reach server logs.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from ml import billing, learning, mail, store
from ml.accounts import MAX_NAME_LEN, MAX_PASSWORD_LEN, AccountError, User
from ml.auth import _bearer, get_control_plane, member_role, require_admin, require_user
from ml.config import get_settings
from ml.security import rate_limit_auth

router = APIRouter()
auth_limited = [Depends(rate_limit_auth)]

RESET_SENT = "If an account uses that email, a link to reset the password is on its way."


class SignupRequest(BaseModel):
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=MAX_PASSWORD_LEN)


class LoginRequest(BaseModel):
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=MAX_PASSWORD_LEN)


class WorkspaceCreate(BaseModel):
    name: str = Field(..., max_length=MAX_NAME_LEN * 2)
    kind: Literal["personal", "business"] = "business"


class NameOnly(BaseModel):
    name: str = Field(..., max_length=MAX_NAME_LEN * 2)


class MemberAdd(BaseModel):
    email: str = Field(..., max_length=254)
    role: Literal["owner", "member", "viewer"]


class SuspendRequest(BaseModel):
    suspended: bool


class EmailOnly(BaseModel):
    email: str = Field(..., max_length=254)


class TokenOnly(BaseModel):
    token: str = Field(..., max_length=200)


class ResetConfirm(BaseModel):
    token: str = Field(..., max_length=200)
    password: str = Field(..., max_length=MAX_PASSWORD_LEN)


class PasswordChange(BaseModel):
    current_password: str = Field(..., max_length=MAX_PASSWORD_LEN)
    new_password: str = Field(..., max_length=MAX_PASSWORD_LEN)


class InviteAccept(BaseModel):
    token: str = Field(..., max_length=200)
    password: Optional[str] = Field(default=None, max_length=MAX_PASSWORD_LEN)


class CloseWorkspace(BaseModel):
    confirm_name: str = Field(..., max_length=MAX_NAME_LEN * 2)


def _user_out(user: User) -> dict[str, Any]:
    return {"id": user.id, "email": user.email, "is_admin": user.is_admin, "email_verified": user.email_verified}


# ---- Sign-up, sign-in, passwords ---------------------------------------------------------


@router.post("/v1/auth/signup", status_code=201, dependencies=auth_limited)
def signup(payload: SignupRequest) -> dict[str, Any]:
    if not get_settings().allow_signup:
        raise HTTPException(403, "Sign-up is closed on this server")
    control = get_control_plane()
    user, workspace = control.signup(payload.email, payload.password, "Personal")
    mail.send_email_check(control, user.email, control.request_email_check(user))
    return {
        "token": control.create_session(user),
        "user": _user_out(user),
        "workspaces": [{"id": workspace.id, "name": workspace.name, "kind": workspace.kind, "role": "owner",
                        "suspended": False}],
    }


@router.post("/v1/auth/login", dependencies=auth_limited)
def login(payload: LoginRequest) -> dict[str, Any]:
    control = get_control_plane()
    user = control.authenticate(payload.email, payload.password)
    return {"token": control.create_session(user), "user": _user_out(user), "workspaces": control.workspaces_for(user)}


@router.post("/v1/auth/logout", status_code=204)
def logout(creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer)) -> None:
    require_user(creds)
    get_control_plane().revoke_session(creds.credentials)  # type: ignore[union-attr]


@router.post("/v1/auth/password-reset", status_code=202, dependencies=auth_limited)
def password_reset_request(payload: EmailOnly) -> dict[str, Any]:
    control = get_control_plane()
    found = control.request_password_reset(payload.email)
    if found:
        mail.send_password_reset(control, *found)
    return {"detail": RESET_SENT}  # same answer whether or not the account exists


@router.post("/v1/auth/password-reset/confirm", dependencies=auth_limited)
def password_reset_confirm(payload: ResetConfirm) -> dict[str, Any]:
    control = get_control_plane()
    user = control.reset_password(payload.token, payload.password)
    mail.send_password_changed(control, user.email)
    return {"detail": "Your password is changed. Sign in with the new one."}


@router.post("/v1/auth/verify-email", status_code=202, dependencies=auth_limited)
def verify_email_request(user: User = Depends(require_user)) -> dict[str, Any]:
    if user.email_verified:
        return {"detail": "Your email is already confirmed."}
    control = get_control_plane()
    mail.send_email_check(control, user.email, control.request_email_check(user))
    return {"detail": f"A confirmation link is on its way to {user.email}."}


@router.post("/v1/auth/verify-email/confirm", dependencies=auth_limited)
def verify_email_confirm(payload: TokenOnly) -> dict[str, Any]:
    email = get_control_plane().confirm_email(payload.token)
    return {"detail": f"Thanks, {email} is confirmed."}


@router.post("/v1/me/password", dependencies=auth_limited)
def change_password(
    payload: PasswordChange, creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer)
) -> dict[str, Any]:
    user = require_user(creds)
    control = get_control_plane()
    control.change_password(user, payload.current_password, payload.new_password, creds.credentials)  # type: ignore[union-attr]
    mail.send_password_changed(control, user.email)
    return {"detail": "Your password is changed. You were signed out on other devices."}


class OnOff(BaseModel):
    on: bool


class DeleteAccount(BaseModel):
    password: str = Field(..., max_length=MAX_PASSWORD_LEN)
    confirm: str = Field(..., max_length=20, description="Type DELETE")


@router.post("/v1/me/delete", dependencies=auth_limited)
def delete_account(payload: DeleteAccount, user: User = Depends(require_user)) -> dict[str, Any]:
    """Delete the account and every workspace only this person is in. Asks for the password."""
    control = get_control_plane()
    if payload.confirm != "DELETE":
        raise HTTPException(422, "Type DELETE to confirm")
    if not control.check_password(user, payload.password):
        raise HTTPException(403, "Your password is wrong")
    to_delete, blocked = control.deletion_plan(user)
    if blocked:
        raise HTTPException(409, "Make someone else an owner of these workspaces first: " + ", ".join(blocked))
    removed = 0
    for ws_id in to_delete:
        removed += store.delete_workspace_data(ws_id)
        learning.delete_workspace_model(ws_id)
        control.delete_workspace(user, ws_id)
    control.delete_user(user)
    return {"detail": "Your account is deleted.", "workspaces_deleted": len(to_delete), "expenses_deleted": removed}


@router.get("/v1/workspaces/{ws_id}/data")
def download_workspace_data(ws_id: str, user: User = Depends(require_user)) -> Any:
    """Everything the workspace holds, as one JSON file (owners only)."""
    from fastapi.responses import JSONResponse

    workspace, _ = member_role(user, ws_id, "owner")
    control = get_control_plane()
    data = {
        "workspace": {"id": workspace.id, "name": workspace.name, "kind": workspace.kind},
        "members": [{"email": m["email"], "role": m["role"]} for m in control.members(ws_id)],
        "expenses": store.expenses_for_export(ws_id, None),
        "income": store.list_income(ws_id, None, 1_000_000, 0)[0],
        "budgets": [{"category": c, "monthly_ngn": k / 100} for c, k in store.budgets(ws_id).items()],
        "rules": store.list_rules(ws_id),
        "corrections": [
            {k: c[k] for k in ("merchant", "narration", "channel", "bank", "category")}
            for c in store.all_corrections(ws_id)
        ],
    }
    control.log(user, ws_id, "workspace.data_download", None)
    return JSONResponse(data, headers={"Content-Disposition": f'attachment; filename="{ws_id}.json"'})


@router.get("/v1/me")
def me(user: User = Depends(require_user)) -> dict[str, Any]:
    control = get_control_plane()
    return {"user": {**_user_out(user), "summary_emails": control.wants_digest(user.id)},
            "workspaces": control.workspaces_for(user)}


@router.post("/v1/me/summary-emails")
def summary_emails(payload: OnOff, user: User = Depends(require_user)) -> dict[str, Any]:
    """Monthly summary and budget alert emails, on or off."""
    get_control_plane().set_digest(user, payload.on)
    return {"summary_emails": payload.on}


@router.post("/v1/invites/accept", dependencies=auth_limited)
def accept_invite(payload: InviteAccept) -> dict[str, Any]:
    control = get_control_plane()
    user, workspace_id, created = control.accept_invite(payload.token, payload.password)
    workspace = control.get_workspace(workspace_id)
    out: dict[str, Any] = {
        "user": _user_out(user),
        "workspace": {"id": workspace_id, "name": workspace.name if workspace else ""},
        "new_account": created,
    }
    if created:
        out["token"] = control.create_session(user)
    else:
        out["detail"] = "You've joined. Sign in to see the workspace."
    return out


# ---- Workspaces, people, API keys ----------------------------------------------------------


@router.post("/v1/workspaces", status_code=201)
def create_workspace(payload: WorkspaceCreate, user: User = Depends(require_user)) -> dict[str, Any]:
    ws = get_control_plane().create_workspace(user, payload.name, payload.kind)
    return {"id": ws.id, "name": ws.name, "kind": ws.kind, "role": "owner", "suspended": False}


@router.patch("/v1/workspaces/{ws_id}")
def rename_workspace(ws_id: str, payload: NameOnly, user: User = Depends(require_user)) -> dict[str, Any]:
    member_role(user, ws_id, "owner")
    return get_control_plane().rename_workspace(user, ws_id, payload.name)


@router.post("/v1/workspaces/{ws_id}/close")
def close_workspace(ws_id: str, payload: CloseWorkspace, user: User = Depends(require_user)) -> dict[str, Any]:
    """Delete the workspace and every expense in it. The owner types its name to confirm."""
    workspace, _ = member_role(user, ws_id, "owner")
    if payload.confirm_name.strip() != workspace.name:
        raise HTTPException(422, "Type the workspace's name exactly to close it")
    removed = store.delete_workspace_data(ws_id)
    learning.delete_workspace_model(ws_id)
    get_control_plane().delete_workspace(user, ws_id)
    return {"detail": f"Closed {workspace.name} and deleted {removed} expenses.", "expenses_deleted": removed}


@router.get("/v1/workspaces/{ws_id}/members")
def list_members(ws_id: str, user: User = Depends(require_user)) -> dict[str, Any]:
    member_role(user, ws_id)
    return {"members": get_control_plane().members(ws_id)}


@router.post("/v1/workspaces/{ws_id}/members", status_code=201)
def add_member(ws_id: str, payload: MemberAdd, user: User = Depends(require_user)) -> dict[str, Any]:
    workspace, _ = member_role(user, ws_id, "owner")
    control = get_control_plane()
    billing.check_people(control, ws_id)
    try:
        added = control.add_member(user, ws_id, payload.email, payload.role)
        return {"status": "added", **added}
    except AccountError as exc:
        if exc.status != 404:
            raise
    token = control.invite(user, ws_id, payload.email, payload.role)
    email = payload.email.strip().lower()
    mail.send_invite(control, email, token, workspace.name, user.email, payload.role)
    return {"status": "invited", "email": email, "role": payload.role}


@router.get("/v1/workspaces/{ws_id}/invites")
def list_invites(ws_id: str, user: User = Depends(require_user)) -> dict[str, Any]:
    member_role(user, ws_id, "owner")
    return {"invites": get_control_plane().pending_invites(ws_id)}


@router.delete("/v1/workspaces/{ws_id}/invites/{invite_id}", status_code=204)
def cancel_invite(ws_id: str, invite_id: int, user: User = Depends(require_user)) -> None:
    member_role(user, ws_id, "owner")
    get_control_plane().cancel_invite(user, ws_id, invite_id)


@router.delete("/v1/workspaces/{ws_id}/members/{member_id}", status_code=204)
def remove_member(ws_id: str, member_id: int, user: User = Depends(require_user)) -> None:
    member_role(user, ws_id, "viewer" if member_id == user.id else "owner")
    get_control_plane().remove_member(user, ws_id, member_id)


@router.get("/v1/workspaces/{ws_id}/api-keys")
def list_api_keys(ws_id: str, user: User = Depends(require_user)) -> dict[str, Any]:
    member_role(user, ws_id, "owner")
    return {"api_keys": get_control_plane().list_api_keys(ws_id)}


@router.post("/v1/workspaces/{ws_id}/api-keys", status_code=201)
def create_api_key(ws_id: str, payload: NameOnly, user: User = Depends(require_user)) -> dict[str, Any]:
    """The key is shown once; only its hash is stored."""
    member_role(user, ws_id, "owner")
    return get_control_plane().create_api_key(user, ws_id, payload.name)


@router.delete("/v1/workspaces/{ws_id}/api-keys/{key_id}", status_code=204)
def revoke_api_key(ws_id: str, key_id: int, user: User = Depends(require_user)) -> None:
    member_role(user, ws_id, "owner")
    get_control_plane().revoke_api_key(user, ws_id, key_id)


@router.get("/v1/workspaces/{ws_id}/audit")
def workspace_audit(ws_id: str, user: User = Depends(require_user)) -> dict[str, Any]:
    member_role(user, ws_id, "owner")
    return {"entries": get_control_plane().audit_entries(ws_id)}


# ---- Billing ---------------------------------------------------------------------------------


class CheckoutRequest(BaseModel):
    plan: str = Field(..., max_length=20)


class VerifyRequest(BaseModel):
    reference: str = Field(..., pattern=r"^et_[0-9a-f]{24}$")


class SetPlan(BaseModel):
    plan: str = Field(..., max_length=20)
    days: int = Field(..., ge=0, le=3660)


@router.get("/v1/workspaces/{ws_id}/billing")
def billing_status(ws_id: str, user: User = Depends(require_user)) -> dict[str, Any]:
    _, role = member_role(user, ws_id, "viewer")
    return billing.status(get_control_plane(), ws_id, include_payments=role == "owner")


@router.post("/v1/workspaces/{ws_id}/billing/checkout")
def billing_checkout(ws_id: str, payload: CheckoutRequest, user: User = Depends(require_user)) -> dict[str, Any]:
    member_role(user, ws_id, "owner")
    # Paystack adds ?reference=... to this address; the web app picks it up and checks the payment.
    callback = f"{mail.public_url()}/"
    return billing.start_checkout(get_control_plane(), user, ws_id, payload.plan, callback)


@router.post("/v1/workspaces/{ws_id}/billing/verify")
def billing_verify(ws_id: str, payload: VerifyRequest, user: User = Depends(require_user)) -> dict[str, Any]:
    member_role(user, ws_id, "owner")
    return billing.verify_payment(get_control_plane(), ws_id, payload.reference)


@router.post("/v1/billing/paystack/webhook", include_in_schema=False)
async def paystack_webhook(request: Request) -> dict[str, str]:
    raw = await request.body()
    ok = await run_in_threadpool(
        billing.handle_webhook, get_control_plane(), raw, request.headers.get("x-paystack-signature", "")
    )
    if not ok:
        raise HTTPException(401, "Bad signature")
    return {"status": "ok"}


# ---- Platform admin ------------------------------------------------------------------------


@router.post("/v1/admin/workspaces/{ws_id}/plan")
def admin_set_plan(ws_id: str, payload: SetPlan, admin: User = Depends(require_admin)) -> dict[str, Any]:
    return billing.admin_set_plan(get_control_plane(), admin, ws_id, payload.plan, payload.days)



@router.get("/v1/admin/workspaces")
def admin_workspaces(_: User = Depends(require_admin)) -> dict[str, Any]:
    control = get_control_plane()
    rows = control.admin_list_workspaces()
    for r in rows:
        r["expenses"] = store.count_expenses(r["id"])
        r["plan"] = billing.subscription(control, r["id"])["plan"]
        r["expenses_this_month"] = billing.expenses_used(control, r["id"])
    return {"workspaces": rows}


@router.get("/v1/admin/users")
def admin_users(_: User = Depends(require_admin)) -> dict[str, Any]:
    return {"users": get_control_plane().admin_list_users()}


@router.post("/v1/admin/workspaces/{ws_id}/suspend")
def admin_suspend(ws_id: str, payload: SuspendRequest, admin: User = Depends(require_admin)) -> dict[str, Any]:
    get_control_plane().set_suspended(admin, ws_id, payload.suspended)
    return {"id": ws_id, "suspended": payload.suspended}


@router.get("/v1/admin/emails")
def admin_emails(_: User = Depends(require_admin)) -> dict[str, Any]:
    return {"smtp_configured": mail.smtp_configured(), "emails": mail.outbox_status(get_control_plane())}


class FeedbackIn(BaseModel):
    kind: Literal["broken", "confusing", "idea", "other"]
    message: str = Field(..., max_length=4000)
    page: str = Field(default="", max_length=80)


class FeedbackDone(BaseModel):
    done: bool


@router.post("/v1/feedback", status_code=201, dependencies=auth_limited)
def send_feedback(payload: FeedbackIn, user: User = Depends(require_user)) -> dict[str, Any]:
    get_control_plane().add_feedback(user, payload.kind, payload.message, payload.page)
    return {"detail": "Thank you. Your message has been saved and will be read."}


@router.get("/v1/admin/feedback")
def admin_feedback(_: User = Depends(require_admin)) -> dict[str, Any]:
    return {"feedback": get_control_plane().list_feedback()}


@router.post("/v1/admin/feedback/{feedback_id}")
def admin_close_feedback(feedback_id: int, payload: FeedbackDone, _: User = Depends(require_admin)) -> dict[str, Any]:
    get_control_plane().close_feedback(feedback_id, payload.done)
    return {"id": feedback_id, "done": payload.done}


@router.get("/v1/admin/audit")
def admin_audit(_: User = Depends(require_admin)) -> dict[str, Any]:
    return {"entries": get_control_plane().audit_entries()}
