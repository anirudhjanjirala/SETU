"""Workspace selection is per request. Never store a global active workspace."""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from server.database import scope
from server.identity import Actor, DB, protect_write
from server.models import (
    Branch, BranchGrant, IdentityAudit, Membership, PlatformRole, Role, RolePermission,
    Staff, User, Workspace, WorkspaceAudit,
)

router = APIRouter(prefix="/api/v1/workspaces", dependencies=[Depends(protect_write)])
platform = APIRouter(prefix="/api/platform/v1")


class Named(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)


class MemberUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str
    active: bool = Field(strict=True)
    branches: set[UUID] = Field(default_factory=set, max_length=100)


@dataclass(frozen=True)
class Access:
    workspace: Workspace
    membership: Membership
    permissions: frozenset[str]

    def require(self, permission: str):
        if permission not in self.permissions:
            raise HTTPException(403, "Permission denied.")


def authorize(workspace_id: UUID, actor: Actor, db: DB):
    membership = db.get(Membership, (workspace_id, actor.id))
    if not membership or not membership.active:
        raise HTTPException(403, "Workspace access denied.")
    scope(db, "app.tenant_id", membership.workspace_id)
    workspace = db.get(Workspace, membership.workspace_id)
    if not workspace or not workspace.active:
        raise HTTPException(403, "Workspace access denied.")
    permissions = set(db.scalars(select(RolePermission.permission).where(RolePermission.role == membership.role)))
    try:
        from server.security_models import CustomRole, WorkspaceRoleAssignment
        assigned_ids = list(db.scalars(select(WorkspaceRoleAssignment.custom_role_id).where(
            WorkspaceRoleAssignment.workspace_id == membership.workspace_id,
            WorkspaceRoleAssignment.user_id == actor.id,
        )))
        if assigned_ids:
            custom_roles = db.scalars(select(CustomRole).where(
                CustomRole.workspace_id == membership.workspace_id,
                CustomRole.id.in_(assigned_ids),
                CustomRole.archived.is_(False),
            )).all()
            for cr in custom_roles:
                permissions.update(p for p in (cr.permissions or []) if isinstance(p, str))
    except Exception:
        pass
    access = Access(workspace, membership, frozenset(permissions))
    access.require("workspace.read")
    return access


Authorized = Annotated[Access, Depends(authorize)]


def audit(db, access, event, **fields):
    db.add(WorkspaceAudit(workspace_id=access.workspace.id, actor_id=access.membership.user_id,
                          event=event, **fields))


@router.get("")
def memberships(actor: Actor, db: DB):
    rows = db.scalars(select(Membership).where(Membership.user_id == actor.id, Membership.active))
    return [{"workspace_id": row.workspace_id, "role": row.role} for row in rows]


@router.post("", status_code=201)
def create_workspace(body: Named, actor: Actor, db: DB):
    workspace_id = uuid4()
    scope(db, "app.tenant_id", workspace_id)
    db.add(Workspace(id=workspace_id, name=body.name))
    db.flush()
    db.add(Membership(workspace_id=workspace_id, user_id=actor.id, role="Owner"))
    db.flush()
    db.add(WorkspaceAudit(workspace_id=workspace_id, actor_id=actor.id, target_id=actor.id,
                          event="membership.created", role="Owner"))
    return {"id": workspace_id}


@router.get("/{workspace_id}")
def read_workspace(access: Authorized, db: DB):
    audit(db, access, "workspace.selected")
    return {"id": access.workspace.id, "name": access.workspace.name,
            "permissions": sorted(p for p in access.permissions if not p.startswith("crm.")),
            "crm_permissions": sorted(p for p in access.permissions if p.startswith("crm."))}


@router.get("/{workspace_id}/branches")
def list_branches(access: Authorized, db: DB):
    """List only branches the authenticated workspace member may select."""
    rows = db.scalars(select(Branch).where(Branch.workspace_id == access.workspace.id).order_by(Branch.name, Branch.id))
    if access.membership.role in {"Owner", "Admin"}:
        return [{"id": row.id, "name": row.name} for row in rows]
    grants = set(db.scalars(select(BranchGrant.branch_id).where(
        BranchGrant.workspace_id == access.workspace.id,
        BranchGrant.user_id == access.membership.user_id,
    )))
    return [{"id": row.id, "name": row.name} for row in rows if row.id in grants]


@router.get("/{workspace_id}/members")
def list_members(access: Authorized, db: DB):
    access.require("members.manage")
    rows = db.execute(select(User.id, User.email, Membership.role, Membership.active).join(
        Membership, Membership.user_id == User.id
    ).where(Membership.workspace_id == access.workspace.id)
      .order_by(User.email, User.id)).all()
    grants: dict[UUID, list[str]] = {}
    for grant in db.scalars(select(BranchGrant).where(BranchGrant.workspace_id == access.workspace.id)):
        grants.setdefault(grant.user_id, []).append(str(grant.branch_id))
    return [{"user_id": str(user_id), "email": email, "role": role, "active": active,
             "branches": sorted(grants.get(user_id, []))}
            for user_id, email, role, active in rows]


@router.get("/{workspace_id}/members/assignable")
def assignable_members(access: Authorized, db: DB):
    access.require("crm.write")
    rows = db.execute(select(User.id, User.email, Membership.role).join(
        Membership, Membership.user_id == User.id
    ).where(Membership.workspace_id == access.workspace.id, Membership.active, User.active)
      .order_by(User.email, User.id))
    return [{"id": user_id, "email": email, "role": role} for user_id, email, role in rows]


@router.patch("/{workspace_id}")
def update_workspace(body: Named, access: Authorized, db: DB):
    access.require("workspace.update")
    access.workspace.name = body.name
    audit(db, access, "workspace.updated")
    return {"name": body.name}


@router.post("/{workspace_id}/branches", status_code=201)
def create_branch(body: Named, access: Authorized, db: DB):
    access.require("branches.manage")
    branch = Branch(workspace_id=access.workspace.id, name=body.name)
    db.add(branch)
    db.flush()
    audit(db, access, "branch.created", branch_id=branch.id)
    return {"id": branch.id}


def read_branch(db, access: Access, branch_id: UUID):
    workspace_id = access.workspace.id
    branch = db.get(Branch, (workspace_id, branch_id))
    if not branch:
        raise HTTPException(404, "Branch unavailable.")
    if access.membership.role not in {"Owner", "Admin"}:
        grant = db.get(BranchGrant, (workspace_id, access.membership.user_id, branch_id))
        if not grant:
            raise HTTPException(403, "Branch access denied.")
    return branch


@router.get("/{workspace_id}/branches/{branch_id}")
def branch_detail(branch_id: UUID, access: Authorized, db: DB):
    branch = read_branch(db, access, branch_id)
    return {"id": branch.id, "name": branch.name}


@router.get("/{workspace_id}/permissions/{permission}")
def check_permission(permission: str, access: Authorized, db: DB, branch_id: UUID | None = None):
    access.require(permission)
    if branch_id is not None:
        read_branch(db, access, branch_id)
    return {"allowed": True}


@router.put("/{workspace_id}/members/{user_id}")
def manage_member(user_id: UUID, body: MemberUpdate, access: Authorized, db: DB):
    access.require("members.manage")
    wid = access.workspace.id
    if user_id == access.membership.user_id or body.role == "Owner":
        raise HTTPException(403, "Owner and self changes are restricted.")
    if not db.get(Role, body.role) or not db.get(User, user_id):
        raise HTTPException(404, "User or role unavailable.")
    member = db.get(Membership, (wid, user_id), with_for_update=True)
    if member and member.role == "Owner":
        raise HTTPException(403, "Owner changes are restricted.")
    if access.membership.role != "Owner" and (body.role == "Admin" or (member and member.role == "Admin")):
        raise HTTPException(403, "Only owners manage admins.")
    for branch_id in body.branches:
        read_branch(db, access, branch_id)
    if not member:
        member = Membership(workspace_id=wid, user_id=user_id)
        db.add(member)
        audit(db, access, "membership.created", target_id=user_id, role=body.role)
    elif member.role != body.role:
        audit(db, access, "role.changed", target_id=user_id, role=body.role)
    if member.active != body.active:
        event = "membership.enabled" if body.active else "membership.disabled"
        audit(db, access, event, target_id=user_id)
    member.role, member.active = body.role, body.active
    db.flush()
    existing = db.scalars(select(BranchGrant).where(BranchGrant.workspace_id == wid, BranchGrant.user_id == user_id))
    grants = {grant.branch_id: grant for grant in existing}
    desired = body.branches if body.active else set()
    for branch_id in grants.keys() - desired:
        db.delete(grants[branch_id])
        audit(db, access, "branch.revoked", target_id=user_id, branch_id=branch_id)
    for branch_id in desired - grants.keys():
        db.add(BranchGrant(workspace_id=wid, user_id=user_id, branch_id=branch_id))
        audit(db, access, "branch.granted", target_id=user_id, branch_id=branch_id)
    return {"role": member.role, "active": member.active}


@platform.get("/access")
def platform_access(actor: Actor, db: DB):
    permission = db.scalar(select(PlatformRole.permission).join(Staff, Staff.role == PlatformRole.name)
                           .where(Staff.user_id == actor.id))
    allowed = permission == "platform.access"
    db.add(IdentityAudit(actor_id=actor.id, event="platform.allowed" if allowed else "platform.denied"))
    if not allowed:
        return JSONResponse({"detail": "Platform permission required."}, status_code=403)
    return {"allowed": True}

