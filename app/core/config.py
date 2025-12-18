import os
from dotenv import load_dotenv

load_dotenv()

APP_NAME = os.getenv("APP_NAME", "SSO Salud Laboral")
ENV = os.getenv("ENV", "dev")

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "sso_salud_laboral")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_SCHEMA = os.getenv("DB_SCHEMA", "sso")

N8N_WEBHOOK_BASE = os.getenv("N8N_WEBHOOK_BASE", "http://localhost:5678/webhook")
N8N_WEBHOOK_ADMISSION_CONFIRM = os.getenv("N8N_WEBHOOK_ADMISSION_CONFIRM", "/admission-confirm")
N8N_WEBHOOK_RESULTS_READY = os.getenv("N8N_WEBHOOK_RESULTS_READY", "/results-ready")

N8N_WEBHOOK_CONCEPTO_APTITUD = os.getenv(
    "N8N_WEBHOOK_CONCEPTO_APTITUD",
    "http://localhost:5678/webhook-test/sso-concepto-aptitud"
)