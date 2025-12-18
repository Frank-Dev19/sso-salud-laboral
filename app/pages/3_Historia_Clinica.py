import streamlit as st
import pandas as pd

from core.db import fetch_all
from core.audit_service import log_event
from core.config import APP_NAME


from core.auth_guard import require_login
# o require_roles si quieres restringir por rol

user = require_login()
# user["id"], user["full_name"], user["role_name"]

st.set_page_config(page_title=f"{APP_NAME} - Historia Clínica", layout="wide")
st.title("Historia Clínica (MVP)")
st.caption("Flujo: seleccionar admisión → registrar historia clínica → consultar historial → auditoría")

# -----------------------------
# DB helpers
# -----------------------------
def db_get_users():
    return fetch_all("""
        SELECT id, full_name, username
        FROM users
        WHERE is_active = TRUE
        ORDER BY full_name;
    """)

def db_list_admissions(search: str = "", limit: int = 50):
    if search.strip():
        q = f"%{search.strip()}%"
        return fetch_all("""
            SELECT
              a.id AS admission_id,
              a.status,
              a.admission_type,
              a.created_at,
              p.document_number,
              (p.first_name || ' ' || p.last_name) AS patient
            FROM admissions a
            JOIN patients p ON p.id = a.patient_id
            WHERE p.document_number ILIKE %s
               OR (p.first_name || ' ' || p.last_name) ILIKE %s
               OR a.admission_type ILIKE %s
               OR a.status ILIKE %s
            ORDER BY a.created_at DESC
            LIMIT %s;
        """, (q, q, q, q, limit))

    return fetch_all("""
        SELECT
          a.id AS admission_id,
          a.status,
          a.admission_type,
          a.created_at,
          p.document_number,
          (p.first_name || ' ' || p.last_name) AS patient
        FROM admissions a
        JOIN patients p ON p.id = a.patient_id
        ORDER BY a.created_at DESC
        LIMIT %s;
    """, (limit,))

def db_get_patient_by_admission(admission_id: str):
    rows = fetch_all("""
        SELECT
          p.id,
          p.document_type,
          p.document_number,
          p.first_name,
          p.last_name,
          p.birth_date,
          p.sex
        FROM admissions a
        JOIN patients p ON p.id = a.patient_id
        WHERE a.id = %s
        LIMIT 1;
    """, (admission_id,))
    return rows[0] if rows else None

def db_create_history(admission_id, doctor_id, chief_complaint, anamnesis, physical_exam, diagnosis, plan):
    rows = fetch_all("""
        INSERT INTO clinical_history_entries
          (admission_id, doctor_id, chief_complaint, anamnesis, physical_exam, diagnosis, plan)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        RETURNING id;
    """, (
        admission_id,
        doctor_id,
        chief_complaint,
        anamnesis,
        physical_exam,
        diagnosis,
        plan
    ))
    return rows[0]["id"]

def db_list_history(admission_id: str):
    return fetch_all("""
        SELECT
          id,
          chief_complaint,
          anamnesis,
          physical_exam,
          diagnosis,
          plan,
          doctor_id,
          created_at
        FROM clinical_history_entries
        WHERE admission_id = %s
        ORDER BY created_at DESC;
    """, (admission_id,))

# -----------------------------
# Sesión simulada
# -----------------------------
if "current_user_id" not in st.session_state:
    st.session_state.current_user_id = None

st.sidebar.subheader("Sesión (simulada)")
users = db_get_users()

if users:
    labels = ["— Seleccionar —"] + [f"{u['full_name']} (@{u['username']})" for u in users]
    user_map = {f"{u['full_name']} (@{u['username']})": u["id"] for u in users}
    selected_user = st.sidebar.selectbox("Usuario activo", labels)
    st.session_state.current_user_id = user_map.get(selected_user)
else:
    st.sidebar.warning("No hay usuarios activos en la tabla users.")
    st.session_state.current_user_id = None

# -----------------------------
# Selección de admisión
# -----------------------------
st.subheader("1) Seleccionar admisión")
search = st.text_input("Buscar por DNI / nombre / tipo / estado")

admissions = db_list_admissions(search)
if not admissions:
    st.info("No hay admisiones registradas.")
    st.stop()

st.dataframe(pd.DataFrame(admissions), use_container_width=True, hide_index=True)

adm_labels = []
adm_map = {}
for a in admissions:
    label = f"{a['document_number']} | {a['patient']} | {a['admission_type']} | {a['status']} | {str(a['created_at'])[:19]}"
    adm_labels.append(label)
    adm_map[label] = a["admission_id"]

selected_label = st.selectbox("Elegir admisión", adm_labels)
selected_admission_id = adm_map[selected_label]

log_event(
    st.session_state.get("user_id"),
    action="READ",
    entity="admissions",
    entity_id=selected_admission_id,
    details={"from": "historia_clinica_select"}
)

# -----------------------------
# Datos del paciente
# -----------------------------
st.divider()
st.subheader("2) Datos del paciente")

patient = db_get_patient_by_admission(selected_admission_id)
if patient:
    st.json({
        "Documento": f"{patient['document_type']} {patient['document_number']}",
        "Nombre": f"{patient['first_name']} {patient['last_name']}",
        "Sexo": patient.get("sex"),
        "Fecha nacimiento": str(patient.get("birth_date"))
    })

# -----------------------------
# Registrar historia
# -----------------------------
st.divider()
st.subheader("3) Registrar historia clínica")

with st.form("form_history", clear_on_submit=True):
    chief_complaint = st.text_area("Motivo de consulta (chief complaint)", height=80)
    anamnesis = st.text_area("Anamnesis", height=120)
    physical_exam = st.text_area("Examen físico", height=120)
    diagnosis = st.text_area("Diagnóstico presuntivo", height=90)
    plan = st.text_area("Plan / Conducta (opcional)", height=90)

    submit_history = st.form_submit_button("Guardar historia clínica", type="primary")

if submit_history:
    if not anamnesis.strip() or not physical_exam.strip():
        st.error("Anamnesis y examen físico son obligatorios.")
    else:
        history_id = db_create_history(
            admission_id=selected_admission_id,
            doctor_id=st.session_state.get("user_id"),
            chief_complaint=chief_complaint.strip() or None,
            anamnesis=anamnesis.strip(),
            physical_exam=physical_exam.strip(),
            diagnosis=diagnosis.strip() or None,
            plan=plan.strip() or None
        )

        log_event(
            st.session_state.get("user_id"),
            action="CREATE",
            entity="clinical_history_entries",
            entity_id=history_id,
            details={"admission_id": selected_admission_id}
        )

        st.success("Historia clínica registrada correctamente.")
        st.rerun()

# -----------------------------
# Historial
# -----------------------------
st.divider()
st.subheader("4) Historial clínico de la admisión")

history = db_list_history(selected_admission_id)
if history:
    st.dataframe(pd.DataFrame(history), use_container_width=True, hide_index=True)
else:
    st.info("Aún no hay registros de historia clínica para esta admisión.")

st.caption("Siguiente módulo: Concepto de Aptitud (emisión + PDF).")
