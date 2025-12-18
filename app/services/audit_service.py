import json
from app.core.db import execute

def log_event(user_id, action, entity, entity_id=None, details=None, ip_address=None):
    execute("""
        INSERT INTO audit_logs (user_id, action, entity, entity_id, details, ip_address)
        VALUES (%s, %s, %s, %s, %s::jsonb, %s)
    """, (
        user_id, action, entity, entity_id,
        json.dumps(details or {}),
        ip_address
    ))
