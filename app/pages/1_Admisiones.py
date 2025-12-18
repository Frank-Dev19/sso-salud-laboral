import streamlit as st
import pandas as pd
from datetime import datetime, timedelta, date

from core.db import fetch_all, execute
from core.config import APP_NAME
from core.audit_service import log_event

from core.auth_guard import require_login
# o require_roles si quieres restringir por rol

user = require_login()
# user["id"], user["full_name"], user["role_name"]


# -----------------------------
# Helpers (DB)
# -----------------------------

def db_get_roles():
    return fetch_all("SELECT id, name FROM roles ORDER BY name;")

def db_get_users():
    return fetch_all("SELECT id, full_name, username, role_id, is_active FROM users WHERE is_active = TRUE ORDER BY full_name;")

def db_get_companies(search_text: str = ""):
    if search_text.strip():
        q = f"%{search_text.strip()}%"
        return fetch_all("""
            SELECT id, ruc, legal_name, trade_name
            FROM companies
            WHERE legal_name ILIKE %s OR trade_name ILIKE %s OR ruc ILIKE %s
            ORDER BY legal_name
            LIMIT 50;
        """, (q, q, q))
    return fetch_all("""
        SELECT id, ruc, legal_name, trade_name
        FROM companies
        ORDER BY legal_name
        LIMIT 50;
    """)

def db_find_patient_by_doc(doc_number: str):
    rows = fetch_all("""
        SELECT *
        FROM patients
        WHERE document_number = %s
        LIMIT 1;
    """, (doc_number.strip(),))
    return rows[0] if rows else None

def db_create_patient(payload: dict):
    rows = fetch_all("""
        INSERT INTO patients
          (document_type, document_number, first_name, last_name, birth_date, sex, email, phone, address)
        VALUES
          (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING id;
    """, (
        payload["document_type"],
        payload["document_number"],
        payload["first_name"],
        payload["last_name"],
        payload.get("birth_date"),
        payload.get("sex"),
        payload.get("email"),
        payload.get("phone"),
        payload.get("address"),
    ))
    return rows[0]["id"]

def db_find_company_by_ruc(ruc: str):
    rows = fetch_all("""
        SELECT *
        FROM companies
        WHERE ruc = %s
        LIMIT 1;
    """, (ruc.strip(),))
    return rows[0] if rows else None

def db_create_company(payload: dict):
    rows = fetch_all("""
        INSERT INTO companies
          (ruc, legal_name, trade_name, address, contact_name, contact_email, contact_phone)
        VALUES
          (%s,%s,%s,%s,%s,%s,%s)
        RETURNING id;
    """, (
        payload.get("ruc"),
        payload["legal_name"],
        payload.get("trade_name"),
        payload.get("address"),
        payload.get("contact_name"),
        payload.get("contact_email"),
        payload.get("contact_phone"),
    ))
    return rows[0]["id"]

def db_create_admission(patient_id: str, company_id: str | None, created_by: str | None, admission_type: str, notes: str):
    rows = fetch_all("""
        INSERT INTO admissions
          (patient_id, company_id, created_by, admission_type, status, notes)
        VALUES
          (%s,%s,%s,%s,'SCHEDULED',%s)
        RETURNING id;
    """, (patient_id, company_id, created_by, admission_type, notes))
    return rows[0]["id"]

def db_create_appointment(admission_id: str, scheduled_start: datetime, scheduled_end: datetime | None, created_by: str | None, channel: str):
    rows = fetch_all("""
        INSERT INTO appointments
          (admission_id, scheduled_start, scheduled_end, status, channel, created_by)
        VALUES
          (%s,%s,%s,'SCHEDULED',%s,%s)
        RETURNING id;
    """, (admission_id, scheduled_start, scheduled_end, channel, created_by))
    return rows[0]["id"]

def db_list_recent_admissions(limit: int = 20):
    return fetch_all("""
        SELECT
          a.id as admission_id,
          a.status,
          a.admission_type,
          a.created_at,
          p.document_number,
          (p.first_name || ' ' || p.last_name) as patient,
          c.legal_name as company
        FROM admissions a
        JOIN patients p ON p.id = a.patient_id
        LEFT JOIN companies c ON c.id = a.company_id
        ORDER BY a.created_at DESC
        LIMIT %s;
    """, (limit,))

# -----------------------------
# “Auth” simple (simulación)
# -----------------------------
def ensure_session_user():
    if "current_user_id" not in st.session_state:
        st.session_state.current_user_id = None
    if "current_username" not in st.session_state:
        st.session_state.current_username = None

def user_selector_sidebar():
    ensure_session_user()
    st.sidebar.subheader("Sesión (simulada)")
    users = db_get_users()

    if not users:
        st.sidebar.warning("No hay usuarios en la BD. Crea al menos 1 en la tabla users para registrar auditoría.")
        st.session_state.current_user_id = None
        st.session_state.current_username = None
        return

    options = [("— Seleccionar —", None)] + [(f"{u['full_name']} (@{u['username']})", u["id"]) for u in users]
    label_to_id = {label: uid for (label, uid) in options}

    selected_label = st.sidebar.selectbox(
        "Usuario activo",
        [x[0] for x in options],
        index=0 if st.session_state.current_user_id is None else None,
    )

    st.session_state.current_user_id = label_to_id.get(selected_label)
    st.session_state.current_username = selected_label if st.session_state.current_user_id else None

# -----------------------------
# UI
# -----------------------------
st.set_page_config(page_title=f"{APP_NAME} - Admisiones", layout="wide")
user_selector_sidebar()

st.title("Admisiones y Turnos (MVP)")
st.caption("Flujo: Buscar/Registrar paciente → (Opcional) empresa → Crear admisión → Crear turno → Auditar acciones")

col_left, col_right = st.columns([1.2, 0.8], gap="large")

with col_left:
    st.subheader("1) Buscar paciente por documento")

    doc_number = st.text_input("DNI / Documento", max_chars=20, placeholder="Ej: 12345678")
    buscar = st.button("Buscar", type="primary")

    patient = None
    if buscar:
        if not doc_number.strip():
            st.warning("Ingresa el número de documento.")
        else:
            patient = db_find_patient_by_doc(doc_number)
            if patient:
                st.success("Paciente encontrado.")
                st.json({
                    "id": patient["id"],
                    "document_number": patient["document_number"],
                    "nombres": patient["first_name"],
                    "apellidos": patient["last_name"],
                    "email": patient.get("email"),
                    "telefono": patient.get("phone"),
                })
                log_event(
                    st.session_state.get("user_id"),
                    action="READ",
                    entity="patients",
                    entity_id=patient["id"],
                    details={"by": "document_number", "value": doc_number},
                )
            else:
                st.info("Paciente no encontrado. Puedes registrarlo abajo.")

    st.divider()
    st.subheader("2) Registrar paciente (si no existe)")

    with st.form("form_patient", clear_on_submit=False):
        p_document_type = st.selectbox("Tipo documento", ["DNI", "CE", "PAS"], index=0)
        p_document_number = st.text_input("Número documento", value=doc_number.strip() if doc_number else "", max_chars=20)
        p_first_name = st.text_input("Nombres", max_chars=80)
        p_last_name = st.text_input("Apellidos", max_chars=120)
        p_birth_date = st.date_input("Fecha nacimiento (opcional)", value=None)
        p_sex = st.selectbox("Sexo (opcional)", ["(no especifica)", "M", "F", "O"], index=0)
        p_email = st.text_input("Email (opcional)")
        p_phone = st.text_input("Teléfono (opcional)")
        p_address = st.text_area("Dirección (opcional)", height=80)

        create_patient = st.form_submit_button("Guardar paciente")

    if create_patient:
        if not p_document_number.strip() or not p_first_name.strip() or not p_last_name.strip():
            st.error("Completa al menos: documento, nombres y apellidos.")
        else:
            existing = db_find_patient_by_doc(p_document_number.strip())
            if existing:
                st.warning("Ya existe un paciente con ese documento. No se registró duplicado.")
            else:
                patient_id = db_create_patient({
                    "document_type": p_document_type,
                    "document_number": p_document_number.strip(),
                    "first_name": p_first_name.strip(),
                    "last_name": p_last_name.strip(),
                    "birth_date": p_birth_date if isinstance(p_birth_date, date) else None,
                    "sex": None if p_sex == "(no especifica)" else p_sex,
                    "email": p_email.strip() or None,
                    "phone": p_phone.strip() or None,
                    "address": p_address.strip() or None,
                })
                st.success("Paciente registrado correctamente.")
                log_event(
                    st.session_state.get("user_id"),
                    action="CREATE",
                    entity="patients",
                    entity_id=patient_id,
                    details={"document_number": p_document_number.strip()},
                )
                st.session_state["last_patient_id"] = patient_id

with col_right:
    st.subheader("3) Empresa (opcional)")

    company_mode = st.radio(
        "Asociar empresa a la admisión",
        ["Sin empresa", "Seleccionar existente", "Registrar nueva"],
        index=1
    )

    selected_company_id = None
    selected_company_label = None

    if company_mode == "Seleccionar existente":
        company_search = st.text_input("Buscar empresa (RUC / razón social)", placeholder="Ej: 20... o nombre")
        companies = db_get_companies(company_search)
        if companies:
            labels = []
            label_to_id = {}
            for c in companies:
                label = f"{c.get('legal_name')} ({c.get('ruc') or 'sin RUC'})"
                labels.append(label)
                label_to_id[label] = c["id"]

            selected_company_label = st.selectbox("Empresa", labels)
            selected_company_id = label_to_id[selected_company_label]
        else:
            st.info("No hay resultados. Prueba otro término o registra nueva empresa.")

    elif company_mode == "Registrar nueva":
        with st.form("form_company", clear_on_submit=False):
            c_ruc = st.text_input("RUC (opcional, 11 dígitos)", max_chars=11)
            c_legal_name = st.text_input("Razón social (obligatorio)", max_chars=200)
            c_trade_name = st.text_input("Nombre comercial (opcional)", max_chars=200)
            c_address = st.text_area("Dirección (opcional)", height=60)
            c_contact_name = st.text_input("Contacto (opcional)", max_chars=120)
            c_contact_email = st.text_input("Email contacto (opcional)")
            c_contact_phone = st.text_input("Teléfono contacto (opcional)")
            create_company = st.form_submit_button("Guardar empresa")

        if create_company:
            if not c_legal_name.strip():
                st.error("La razón social es obligatoria.")
            else:
                if c_ruc.strip():
                    exists = db_find_company_by_ruc(c_ruc.strip())
                    if exists:
                        st.warning("Ya existe una empresa con ese RUC. Se usará la existente.")
                        selected_company_id = exists["id"]
                    else:
                        selected_company_id = db_create_company({
                            "ruc": c_ruc.strip() or None,
                            "legal_name": c_legal_name.strip(),
                            "trade_name": c_trade_name.strip() or None,
                            "address": c_address.strip() or None,
                            "contact_name": c_contact_name.strip() or None,
                            "contact_email": c_contact_email.strip() or None,
                            "contact_phone": c_contact_phone.strip() or None,
                        })
                        st.success("Empresa registrada correctamente.")
                        log_event(
                            st.session_state.get("user_id"),
                            action="CREATE",
                            entity="companies",
                            entity_id=selected_company_id,
                            details={"ruc": c_ruc.strip() or None, "legal_name": c_legal_name.strip()},
                        )

    st.divider()
    st.subheader("4) Crear admisión + turno")

    # Defaults
    default_start = datetime.now().replace(second=0, microsecond=0) + timedelta(hours=1)
    default_end = default_start + timedelta(minutes=30)

    # Si registraste paciente hace poco, úsalo
    last_patient_id = st.session_state.get("last_patient_id")

    patient_pick_mode = st.radio("Paciente para admisión", ["Usar DNI buscado", "Usar último paciente creado (sesión)"], index=0)
    admission_patient_id = None

    if patient_pick_mode == "Usar último paciente creado (sesión)":
        if last_patient_id:
            admission_patient_id = last_patient_id
            st.success("Se usará el último paciente registrado en esta sesión.")
        else:
            st.warning("Aún no hay “último paciente creado”. Registra un paciente o busca por DNI.")
    else:
        if doc_number.strip():
            p = db_find_patient_by_doc(doc_number.strip())
            if p:
                admission_patient_id = p["id"]
                st.success(f"Paciente listo: {p['first_name']} {p['last_name']} ({p['document_number']})")
            else:
                st.warning("El DNI ingresado no corresponde a un paciente registrado. Regístralo primero.")
        else:
            st.info("Ingresa un DNI arriba o registra un paciente.")

    admission_type = st.selectbox("Tipo de admisión", ["PREOCUPACIONAL", "PERIODICO", "RETIRO", "REINCORPORACION", "OTROS"], index=0)
    channel = st.selectbox("Canal", ["PRESENCIAL", "VIRTUAL", "MIXTO"], index=0)

    scheduled_start = st.date_input("Fecha de cita", value=default_start.date())
    start_time = st.time_input("Hora inicio", value=default_start.time())
    duration_min = st.number_input("Duración (min)", min_value=10, max_value=240, value=30, step=10)

    notes = st.text_area("Notas / Observaciones (opcional)", height=90)

    create_admission_btn = st.button("Crear admisión y turno", type="primary", disabled=(admission_patient_id is None))

    if create_admission_btn:
        try:
            start_dt = datetime.combine(scheduled_start, start_time)
            end_dt = start_dt + timedelta(minutes=int(duration_min))

            admission_id = db_create_admission(
                patient_id=admission_patient_id,
                company_id=selected_company_id,
                created_by=st.session_state.current_user_id,
                admission_type=admission_type,
                notes=notes.strip() or None
            )
            log_event(
                st.session_state.get("user_id"),
                action="CREATE",
                entity="admissions",
                entity_id=admission_id,
                details={
                    "admission_type": admission_type,
                    "status": "SCHEDULED",
                    "company_id": selected_company_id
                },
            )

            appointment_id = db_create_appointment(
                admission_id=admission_id,
                scheduled_start=start_dt,
                scheduled_end=end_dt,
                created_by=st.session_state.current_user_id,
                channel=channel
            )
            log_event(
                st.session_state.get("user_id"),
                action="CREATE",
                entity="appointments",
                entity_id=appointment_id,
                details={"admission_id": admission_id, "channel": channel, "start": start_dt.isoformat()},
            )

            st.success("Admisión y turno creados correctamente.")
            st.info(f"admission_id: {admission_id}")
            st.info(f"appointment_id: {appointment_id}")

        except Exception as e:
            st.error("Ocurrió un error al crear la admisión.")
            st.exception(e)

st.divider()
st.subheader("Últimas admisiones registradas")
try:
    rows = db_list_recent_admissions(30)
    if rows:
        df = pd.DataFrame(rows)
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("Aún no hay admisiones registradas.")
except Exception as e:
    st.error("No se pudo listar admisiones.")
    st.exception(e)

st.caption("Siguiente paso: Laboratorio (muestras + resultados) y luego n8n para notificaciones.")
