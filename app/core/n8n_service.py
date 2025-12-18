# app/core/n8n_service.py
import requests
from core.config import N8N_WEBHOOK_CONCEPTO_APTITUD

def send_concepto_aptitud(payload: dict) -> tuple[bool, str]:
    """
    Envía el payload al webhook de n8n.
    Retorna (ok, msg).
    """
    try:
        r = requests.post(
            N8N_WEBHOOK_CONCEPTO_APTITUD,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=10,
        )
        r.raise_for_status()
        return True, r.text
    except Exception as e:
        return False, str(e)
