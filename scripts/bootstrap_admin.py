"""Explicit local bootstrap script for creating or promoting a Platform Super Admin.

Usage (requires MIGRATION_DATABASE_URL in environment):
    set PLATFORM_ADMIN_EMAIL=admin@example.com
    set PLATFORM_ADMIN_PASSWORD=<strong-password-12+-chars>
    python -m scripts.bootstrap_admin

Never hardcode administrator passwords in source files or version control.
"""

from __future__ import annotations

import getpass
import os
from uuid import uuid4

from argon2 import PasswordHasher
from sqlalchemy import text

from server.database import make_engine

VALID_ROLES = {
    "Platform Super Admin",
    "Super Admin",
    "Operations Admin",
    "Support Admin",
    "Finance Admin",
    "Read-only Analyst",
}


def main():
    url = os.environ.get("MIGRATION_DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("MIGRATION_DATABASE_URL must be set for administrator bootstrap.")
    email = os.environ.get("PLATFORM_ADMIN_EMAIL", "").strip().casefold()
    if not email:
        email = input("Administrator email: ").strip().casefold()
    if "@" not in email or len(email) > 320:
        raise SystemExit("Provide a valid administrator email.")
    password = os.environ.get("PLATFORM_ADMIN_PASSWORD", "")
    if not password:
        password = getpass.getpass("Administrator password (min 12 chars): ")
    if not 12 <= len(password) <= 256:
        raise SystemExit("Password must be between 12 and 256 characters.")
    role = os.environ.get("PLATFORM_ADMIN_ROLE", "Platform Super Admin").strip()
    if role not in VALID_ROLES:
        raise SystemExit(f"Invalid role. Choose one of: {sorted(VALID_ROLES)}")

    hasher = PasswordHasher()
    engine = make_engine(url)
    try:
        with engine.begin() as conn:
            uid = conn.scalar(text("SELECT id FROM users WHERE email = :email"), {"email": email})
            if not uid:
                uid = uuid4()
                conn.execute(
                    text("INSERT INTO users(id, email, password_hash, active) VALUES (:id, :email, :hash, true)"),
                    {"id": uid, "email": email, "hash": hasher.hash(password)},
                )
            else:
                conn.execute(text("UPDATE users SET active = true WHERE id = :id"), {"id": uid})
            conn.execute(
                text("""
                    INSERT INTO platform_staff(user_id, role, active)
                    VALUES (:uid, :role, true)
                    ON CONFLICT (user_id) DO UPDATE SET role = EXCLUDED.role, active = true
                """),
                {"uid": uid, "role": role},
            )
            conn.execute(
                text("""
                    INSERT INTO platform_audit(id, actor_id, event, target_type, target_id, reason, details)
                    VALUES (:id, :uid, 'platform.staff.bootstrapped', 'user', :uid, 'CLI bootstrap', '{}'::jsonb)
                """),
                {"id": uuid4(), "uid": uid},
            )
        print(f"Platform administrator configured: {email} ({role})")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
