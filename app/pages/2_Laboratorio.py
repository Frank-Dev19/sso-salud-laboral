import streamlit as st
import pandas as pd
from datetime import datetime
import uuid

from core.db import fetch_all
from core.audit_service import log_event
from core.config import APP_NAME


from core.auth_guard import require_login
# o require_roles si quieres restringir por rol

user = require_login()
# user["id"], user["full_name"], user["role_name"]


# ------------------------------------------------------------
# Config UI
# ------------------------------------------------------------
st.set_page_config(page_title=f"{APP_NAME} - Laboratorio", layout="wide")
st.title("Laboratorio Clínico (MVP)")
st.caption("Flujo: seleccionar admisión → crear/gestionar exámenes → registrar muestra → registrar resultados → cambiar estados + auditoría")

# ------------------------------------------------------------
# Helpers DB
# ------------------------------------------------------------
def db_get_users():
    return fetch_all("SELECT id, full_name, username FROM users WHERE is_active = TRUE ORDER BY full_name;")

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
              (p.first_name || ' ' || p.last_name) AS patient,
              c.legal_name AS company
            FROM admissions a
            JOIN patients p ON p.id = a.patient_id
            LEFT JOIN companies c ON c.id = a.company_id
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
          (p.first_name || ' ' || p.last_name) AS patient,
          c.legal_name AS company
        FROM admissions a
        JOIN patients p ON p.id = a.patient_id
        LEFT JOIN companies c ON c.id = a.company_id
        ORDER BY a.created_at DESC
        LIMIT %s;
    """, (limit,))

def db_list_exams(admission_id: str):
    return fetch_all("""
        SELECT id, exam_name, exam_area, status, created_at
        FROM admission_exams
        WHERE admission_id = %s
        ORDER BY created_at DESC;
    """, (admission_id,))

def db_create_exam(admission_id: str, exam_name: str, exam_area: str):
    rows = fetch_all("""
        INSERT INTO admission_exams (admission_id, exam_name, exam_area, status)
        VALUES (%s, %s, %s, 'PENDING')
        RETURNING id;
    """, (admission_id, exam_name, exam_area))
    return rows[0]["id"]

def db_update_exam_status(exam_id: str, status: str):
    fetch_all("""
        UPDATE admission_exams
        SET status = %s
        WHERE id = %s
        RETURNING id;
    """, (status, exam_id))

def db_list_samples(exam_id: str):
    return fetch_all("""
        SELECT id, sample_code, received_at, delivered_at, status, observations, registered_by, created_at
        FROM lab_samples
        WHERE admission_exam_id = %s
        ORDER BY created_at DESC;
    """, (exam_id,))

def db_create_sample(exam_id: str, sample_code: str, registered_by: str | None, observations: str | None):
    rows = fetch_all("""
        INSERT INTO lab_samples (admission_exam_id, sample_code, status, registered_by, observations)
        VALUES (%s, %s, 'RECIBIDA', %s, %s)
        RETURNING id;
    """, (exam_id, sample_code, registered_by, observations))
    return rows[0]["id"]

def db_update_sample_status(sample_id: str, status: str):
    # delivered_at solo si COMPLETADA
    if status == "COMPLETADA":
        fetch_all("""
            UPDATE lab_samples
            SET status = %s, delivered_at = now(), updated_at = now()
            WHERE id = %s
            RETURNING id;
        """, (status, sample_id))
    else:
        fetch_all("""
            UPDATE lab_samples
            SET status = %s, updated_at = now()
            WHERE id = %s
            RETURNING id;
        """, (status, sample_id))

def db_list_results(sample_id: str):
    return fetch_all("""
        SELECT id, test_name, result_value, unit, ref_range, flag, observations, created_at
        FROM lab_results
        WHERE sample_id = %s
        ORDER BY created_at DESC;
    """, (sample_id,))

def db_add_result(sample_id: str, test_name: str, result_value: str | None, unit: str | None,
                  ref_range: str | None, flag: str, observations: str | None, registered_by: str | None):
    rows = fetch_all("""
        INSERT INTO lab_results (sample_id, test_name, result_value, unit, ref_range, flag, observations, registered_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING id;
    """, (sample_id, test_name, result_value, unit, ref_range, flag, observations, registered_by))
    return rows[0]["id"]

def db_mark_exam_done_if_completed(exam_id: str):
    # Si existe al menos 1 muestra COMPLETADA para el examen, marca exam DONE
    rows = fetch_all("""
        SELECT COUNT(*)::int AS completed
        FROM lab_samples
        WHERE admission_exam_id = %s AND status = 'COMPLETADA';
    """, (exam_id,))
    if rows and rows[0]["completed"] > 0:
        db_update_exam_status(exam_id, "DONE")
        return True
    return False

# ------------------------------------------------------------
# “Sesión simulada” (igual que en Admisiones)
# ------------------------------------------------------------
if "current_user_id" not in st.session_state:
    st.session_state.current_user_id = None

st.sidebar.subheader("Sesión (simulada)")
users = db_get_users()
if users:
    labels = ["— Seleccionar —"] + [f"{u['full_name']} (@{u['username']})" for u in users]
    label_to_id = {f"{u['full_name']} (@{u['username']})": u["id"] for u in users}

    selected = st.sidebar.selectbox("Usuario activo", labels, index=0)
    st.session_state.current_user_id = label_to_id.get(selected)
else:
    st.sidebar.warning("No hay usuarios activos en la tabla users. (Puedes crear uno en pgAdmin).")
    st.session_state.current_user_id = None

# ------------------------------------------------------------
# Selección de admisión
# ------------------------------------------------------------
st.subheader("1) Seleccionar admisión")
search = st.text_input("Buscar por DNI / nombre / estado / tipo", placeholder="Ej: 74859632 o Juan Perez")
admissions = db_list_admissions(search, limit=50)

if not admissions:
    st.info("No hay admisiones para mostrar. Crea una admisión en el módulo Admisiones.")
    st.stop()

df_adm = pd.DataFrame(admissions)
st.dataframe(df_adm, use_container_width=True, hide_index=True)

# Selector de admisión
admission_labels = []
admission_map = {}
for a in admissions:
    label = f"{a['document_number']} | {a['patient']} | {a['admission_type']} | {a['status']} | {str(a['created_at'])[:19]}"
    admission_labels.append(label)
    admission_map[label] = a["admission_id"]

selected_adm_label = st.selectbox("Elegir admisión para laboratorio", admission_labels)
selected_admission_id = admission_map[selected_adm_label]

log_event(
    st.session_state.get("user_id"),
    action="READ",
    entity="admissions",
    entity_id=selected_admission_id,
    details={"from": "laboratorio_select_admission"}
)

st.divider()

# ------------------------------------------------------------
# Exámenes de la admisión
# ------------------------------------------------------------
st.subheader("2) Exámenes de la admisión (catálogo mínimo)")

colA, colB = st.columns([1.2, 0.8], gap="large")

with colA:
    st.markdown("### Exámenes registrados")
    exams = db_list_exams(selected_admission_id)
    if exams:
        st.dataframe(pd.DataFrame(exams), use_container_width=True, hide_index=True)
    else:
        st.info("Aún no hay exámenes para esta admisión. Crea uno a la derecha.")

with colB:
    st.markdown("### Crear examen")
    with st.form("form_create_exam", clear_on_submit=True):
        exam_name = st.text_input("Nombre del examen", placeholder="Ej: Hemograma, Glucosa, Perfil lipídico")
        exam_area = st.selectbox("Área", ["LAB", "MEDICINA", "AUDIOMETRIA", "OPTOMETRIA", "PSICOLOGIA", "OTROS"], index=0)
        submit_exam = st.form_submit_button("Crear examen", type="primary")

    if submit_exam:
        if not exam_name.strip():
            st.error("El nombre del examen es obligatorio.")
        else:
            exam_id = db_create_exam(selected_admission_id, exam_name.strip(), exam_area)
            st.success("Examen creado.")
            log_event(
                st.session_state.get("user_id"),
                action="CREATE",
                entity="admission_exams",
                entity_id=exam_id,
                details={"admission_id": selected_admission_id, "exam_name": exam_name.strip(), "exam_area": exam_area}
            )
            st.rerun()

st.divider()

# Necesitamos un examen seleccionado para manejar muestras/resultados
exams = db_list_exams(selected_admission_id)
if not exams:
    st.info("Crea al menos un examen para registrar muestras.")
    st.stop()

exam_labels = []
exam_map = {}
for e in exams:
    label = f"{e['exam_name']} | {e['exam_area']} | {e['status']} | {str(e['created_at'])[:19]}"
    exam_labels.append(label)
    exam_map[label] = e["id"]

selected_exam_label = st.selectbox("3) Elegir examen para registrar muestra/resultados", exam_labels)
selected_exam_id = exam_map[selected_exam_label]

log_event(
    st.session_state.get("user_id"),
    action="READ",
    entity="admission_exams",
    entity_id=selected_exam_id,
    details={"from": "laboratorio_select_exam", "admission_id": selected_admission_id}
)

st.divider()

# ------------------------------------------------------------
# Muestras del examen
# ------------------------------------------------------------
st.subheader("4) Muestras del examen")

col1, col2 = st.columns([1.1, 0.9], gap="large")

with col1:
    samples = db_list_samples(selected_exam_id)
    if samples:
        st.dataframe(pd.DataFrame(samples), use_container_width=True, hide_index=True)
    else:
        st.info("Aún no hay muestras para este examen.")

with col2:
    st.markdown("### Registrar muestra")

    # Código de muestra sugerido (único)
    suggested_code = f"SMP-{datetime.now().strftime('%Y%m%d')}-{str(uuid.uuid4())[:8].upper()}"

    with st.form("form_create_sample", clear_on_submit=False):
        sample_code = st.text_input("Código de muestra", value=suggested_code)
        observations = st.text_area("Observaciones (opcional)", height=80)
        submit_sample = st.form_submit_button("Registrar muestra", type="primary")

    if submit_sample:
        if not sample_code.strip():
            st.error("El código de muestra es obligatorio.")
        else:
            try:
                sample_id = db_create_sample(
                    exam_id=selected_exam_id,
                    sample_code=sample_code.strip(),
                    registered_by=st.session_state.get("user_id"),
                    observations=observations.strip() or None
                )
                st.success("Muestra registrada (RECIBIDA).")
                log_event(
                    st.session_state.get("user_id"),
                    action="CREATE",
                    entity="lab_samples",
                    entity_id=sample_id,
                    details={"exam_id": selected_exam_id, "sample_code": sample_code.strip(), "status": "RECIBIDA"}
                )
                # Examen pasa a IN_PROGRESS al menos con 1 muestra
                db_update_exam_status(selected_exam_id, "IN_PROGRESS")
                log_event(
                    st.session_state.get("user_id"),
                    action="UPDATE",
                    entity="admission_exams",
                    entity_id=selected_exam_id,
                    details={"status": "IN_PROGRESS", "reason": "sample_created"}
                )
                st.rerun()
            except Exception as e:
                st.error("Error al registrar muestra (¿sample_code duplicado?).")
                st.exception(e)

st.divider()

# Para registrar resultados necesitamos una muestra seleccionada
samples = db_list_samples(selected_exam_id)
if not samples:
    st.info("Registra una muestra para poder registrar resultados.")
    st.stop()

sample_labels = []
sample_map = {}
for s in samples:
    label = f"{s['sample_code']} | {s['status']} | recibido: {str(s['received_at'])[:19]}"
    sample_labels.append(label)
    sample_map[label] = s["id"]

selected_sample_label = st.selectbox("5) Elegir muestra para registrar resultados / cambiar estado", sample_labels)
selected_sample_id = sample_map[selected_sample_label]

log_event(
    st.session_state.get("user_id"),
    action="READ",
    entity="lab_samples",
    entity_id=selected_sample_id,
    details={"from": "laboratorio_select_sample", "exam_id": selected_exam_id}
)

# ------------------------------------------------------------
# Cambiar estado de muestra
# ------------------------------------------------------------
st.markdown("### Cambiar estado de muestra")
status_options = ["RECIBIDA", "EN_PROCESO", "COMPLETADA", "CANCELADA"]
new_status = st.selectbox("Nuevo estado", status_options, index=0)

if st.button("Actualizar estado", type="secondary"):
    try:
        db_update_sample_status(selected_sample_id, new_status)
        st.success(f"Estado actualizado a {new_status}.")
        log_event(
            st.session_state.get("user_id"),
            action="UPDATE",
            entity="lab_samples",
            entity_id=selected_sample_id,
            details={"status": new_status}
        )

        # Si se completó, marcamos exam DONE (si aplica)
        if new_status == "COMPLETADA":
            changed = db_mark_exam_done_if_completed(selected_exam_id)
            if changed:
                log_event(
                    st.session_state.get("user_id"),
                    action="UPDATE",
                    entity="admission_exams",
                    entity_id=selected_exam_id,
                    details={"status": "DONE", "reason": "sample_completed"}
                )

        st.rerun()
    except Exception as e:
        st.error("No se pudo actualizar el estado de la muestra.")
        st.exception(e)

st.divider()

# ------------------------------------------------------------
# Resultados
# ------------------------------------------------------------
st.subheader("6) Resultados de laboratorio")

colR1, colR2 = st.columns([1.1, 0.9], gap="large")

with colR1:
    results = db_list_results(selected_sample_id)
    if results:
        st.dataframe(pd.DataFrame(results), use_container_width=True, hide_index=True)
    else:
        st.info("Aún no hay resultados registrados para esta muestra.")

with colR2:
    st.markdown("### Registrar resultado")

    with st.form("form_add_result", clear_on_submit=True):
        test_name = st.text_input("Prueba / parámetro", placeholder="Ej: Hb, Hto, Leucocitos, Glucosa")
        result_value = st.text_input("Valor (opcional)", placeholder="Ej: 13.5")
        unit = st.text_input("Unidad (opcional)", placeholder="g/dL, mg/dL, etc.")
        ref_range = st.text_input("Rango referencia (opcional)", placeholder="Ej: 12-16")
        flag = st.selectbox("Bandera", ["NORMAL", "ANORMAL", "CRITICO"], index=0)
        observations = st.text_area("Observaciones (opcional)", height=70)
        submit_result = st.form_submit_button("Guardar resultado", type="primary")

    if submit_result:
        if not test_name.strip():
            st.error("El nombre de la prueba es obligatorio.")
        else:
            try:
                result_id = db_add_result(
                    sample_id=selected_sample_id,
                    test_name=test_name.strip(),
                    result_value=result_value.strip() or None,
                    unit=unit.strip() or None,
                    ref_range=ref_range.strip() or None,
                    flag=flag,
                    observations=observations.strip() or None,
                    registered_by=st.session_state.current_user_id
                )
                st.success("Resultado registrado.")
                log_event(
                    st.session_state.get("user_id"),
                    action="CREATE",
                    entity="lab_results",
                    entity_id=result_id,
                    details={"sample_id": selected_sample_id, "test_name": test_name.strip(), "flag": flag}
                )
                st.rerun()
            except Exception as e:
                st.error("No se pudo registrar el resultado.")
                st.exception(e)

st.caption("Siguiente paso: módulo Historia Clínica y luego Concepto de Aptitud. n8n se integra al final (notificaciones).")
