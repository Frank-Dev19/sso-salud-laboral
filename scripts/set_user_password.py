# scripts/set_user_password.py
import os
import sys

PROJECT_DIR = os.path.dirname(os.path.dirname(__file__))
APP_DIR = os.path.join(PROJECT_DIR, "app")
sys.path.insert(0, APP_DIR)

from core.auth_service import set_password_hash
from core.db import execute

# ===== CONFIGURA ESTO =====
USER_ID = "3c434378-acd6-4b49-8efa-e46ffc1f4c40"
NEW_PASSWORD = "admin1234"
# =========================

hashed = set_password_hash(NEW_PASSWORD)

execute(
    """
    UPDATE sso.users
    SET password_hash = %s,
        updated_at = now()
    WHERE id = %s;
    """,
    (hashed, USER_ID),
)

print("✅ Contraseña asignada correctamente")
