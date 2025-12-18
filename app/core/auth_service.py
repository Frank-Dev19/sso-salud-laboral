# app/core/auth_service.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, List
import bcrypt

from core.db import fetch_all


@dataclass
class AuthUser:
    id: str
    full_name: str
    username: str
    email: Optional[str]
    role_name: str


def _verify_password(plain: str, hashed: str) -> bool:
    if not plain or not hashed:
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def authenticate(login: str, password: str) -> Optional[AuthUser]:
    """
    login: username o email
    """
    login = (login or "").strip()
    password = (password or "").strip()
    if not login or not password:
        return None

    rows = fetch_all(
        """
        SELECT
            u.id,
            u.full_name,
            u.username,
            u.email,
            r.name AS role_name,
            u.password_hash
        FROM users u
        JOIN roles r ON r.id = u.role_id
        WHERE u.is_active = TRUE
          AND (u.username = %s OR u.email = %s)
        LIMIT 1;
        """,
        (login, login),
    )
    if not rows:
        return None

    row = rows[0]
    if not _verify_password(password, row.get("password_hash") or ""):
        return None

    return AuthUser(
        id=str(row["id"]),
        full_name=row["full_name"],
        username=row["username"],
        email=row.get("email"),
        role_name=row["role_name"],
    )


def set_password_hash(plain_password: str) -> str:
    """
    Útil para seed o para módulo admin en el futuro.
    """
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(plain_password.encode("utf-8"), salt)
    return hashed.decode("utf-8")
