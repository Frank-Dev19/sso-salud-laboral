import os
import re
from datetime import datetime

import streamlit as st
import pandas as pd

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import ParagraphStyle

from core.db import fetch_all
from core.audit_service import log_event
from core.config import APP_NAME


from core.auth_guard import require_login
# o require_roles si quieres restringir por rol

from core.n8n_service import send_concepto_aptitud


user = require_login()
# user["id"], user["full_name"], user["role_name"]

# ------------------------------------------------------------
# Config UI
# ------------------------------------------------------------
st.set_page_config(page_title=f"{APP_NAME} - Concepto de Aptitud", layout="wide")
st.title("Concepto de Aptitud (MVP)")
st.caption("Flujo: seleccionar admisión → emitir concepto → generar PDF → guardar en BD → auditoría")

# ------------------------------------------------------------
# Paths
# ------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.dirname(__file__))      # .../app
STORAGE_DIR = os.path.join(BASE_DIR, "storage", "pdfs")    # .../app/storage/pdfs
os.makedirs(STORAGE_DIR, exist_ok=True)

# ------------------------------------------------------------
# DB helpers
# ------------------------------------------------------------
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
              (p.first_name || ' ' || p.last_name) AS patient,
              p.sex,
              p.birth_date,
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
          p.sex,
          p.birth_date,
          c.legal_name AS company
        FROM admissions a
        JOIN patients p ON p.id = a.patient_id
        LEFT JOIN companies c ON c.id = a.company_id
        ORDER BY a.created_at DESC
        LIMIT %s;
    """, (limit,))

def db_get_latest_history_summary(admission_id: str):
    rows = fetch_all("""
        SELECT chief_complaint, anamnesis, physical_exam, diagnosis, plan, created_at
        FROM clinical_history_entries
        WHERE admission_id = %s
        ORDER BY created_at DESC
        LIMIT 1;
    """, (admission_id,))
    return rows[0] if rows else None

def db_get_lab_summary(admission_id: str):
    rows = fetch_all("""
        SELECT
          COUNT(e.id)::int AS total_exams,
          COUNT(e.id) FILTER (WHERE e.status = 'DONE')::int AS done_exams,
          COUNT(s.id) FILTER (WHERE s.status = 'COMPLETADA')::int AS completed_samples
        FROM admission_exams e
        LEFT JOIN lab_samples s ON s.admission_exam_id = e.id
        WHERE e.admission_id = %s;
    """, (admission_id,))
    return rows[0] if rows else {"total_exams": 0, "done_exams": 0, "completed_samples": 0}

def db_get_existing_certificate(admission_id: str):
    rows = fetch_all("""
        SELECT id, decision, restrictions, observations, pdf_url, issued_at, created_at, doctor_id
        FROM fitness_certificates
        WHERE admission_id = %s
        LIMIT 1;
    """, (admission_id,))
    return rows[0] if rows else None

def db_upsert_certificate(
    admission_id: str,
    doctor_id: str | None,
    decision: str,
    restrictions: str | None,
    observations: str | None,
    pdf_url: str
):
    existing = db_get_existing_certificate(admission_id)
    if existing:
        rows = fetch_all("""
            UPDATE fitness_certificates
            SET doctor_id = %s,
                decision = %s,
                restrictions = %s,
                observations = %s,
                pdf_url = %s,
                issued_at = now()
            WHERE admission_id = %s
            RETURNING id;
        """, (doctor_id, decision, restrictions, observations, pdf_url, admission_id))
        return rows[0]["id"], "UPDATE"

    rows = fetch_all("""
        INSERT INTO fitness_certificates
          (admission_id, doctor_id, decision, restrictions, observations, pdf_url)
        VALUES (%s,%s,%s,%s,%s,%s)
        RETURNING id;
    """, (admission_id, doctor_id, decision, restrictions, observations, pdf_url))
    return rows[0]["id"], "CREATE"

# ------------------------------------------------------------
# PDF generator
# ------------------------------------------------------------
def safe_filename(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"[^a-z0-9_\-]+", "_", text)
    return text[:60] if text else "file"

def generate_pdf(path: str, data: dict):
    c = canvas.Canvas(path, pagesize=A4)
    width, height = A4

    # --------- estilos base ----------
    styles = getSampleStyleSheet()
    style_normal = ParagraphStyle(
        "normal",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        leading=13,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#111827"),
    )
    style_small = ParagraphStyle(
        "small",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=12,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#E5E7EB"),  # para header oscuro
    )
    style_h1 = ParagraphStyle(
        "h1",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=18,
        textColor=colors.white,  # para header oscuro
    )

    margin_x = 2.0 * cm

    def draw_p(x, y, w, text, style):
        """
        Paragraph seguro: SIEMPRE wrap antes de drawOn.
        Retorna altura usada.
        """
        p = Paragraph(text if text else "N/A", style)
        aw, ah = p.wrap(w, 1000)
        p.drawOn(c, x, y - ah)
        return ah

    def card(x, y_top, w, h, title=None):
        c.setFillColor(colors.white)
        c.setStrokeColor(colors.HexColor("#E5E7EB"))
        c.setLineWidth(1)
        c.roundRect(x, y_top - h, w, h, 10, stroke=1, fill=1)

        if title:
            c.setFillColor(colors.HexColor("#111827"))
            c.setFont("Helvetica-Bold", 11)
            c.drawString(x + 0.5 * cm, y_top - 0.75 * cm, title)

    def draw_kv(x, y, label, value, value_dx=3.0*cm):
        c.setFont("Helvetica-Bold", 9)
        c.setFillColor(colors.HexColor("#374151"))
        c.drawString(x, y, f"{label}:")
        c.setFont("Helvetica", 10)
        c.setFillColor(colors.HexColor("#111827"))
        c.drawString(x + value_dx, y, str(value) if value is not None else "N/A")

    def draw_wrapped_value(x, y, w, text, style=style_normal):
        # wrapper para valores largos (restricciones/observaciones/motivo)
        return draw_p(x, y, w, (text or "N/A"), style)

    # --------- Badge decisión (color según estado) ----------
    decision = data.get("decision", "N/A")
    badge_color = {
        "APTO": colors.HexColor("#16A34A"),
        "NO_APTO": colors.HexColor("#DC2626"),
        "APTO_CON_RESTRICCIONES": colors.HexColor("#F59E0B"),
    }.get(decision, colors.HexColor("#6B7280"))

    badge_w = 7.6 * cm
    badge_h = 1.05 * cm
    badge_x = width - margin_x - badge_w
    badge_y = height - 2.35 * cm

    # --------- Header con banda ----------
    c.setFillColor(colors.HexColor("#0B1220"))
    c.rect(0, height - 3.2 * cm, width, 3.2 * cm, stroke=0, fill=1)

    # texto header (con wrap seguro)
    header_w = width - 2*margin_x - badge_w - 0.6*cm
    draw_p(
        margin_x,
        height - 2.0 * cm,
        header_w,
        "CONCEPTO DE APTITUD MÉDICA OCUPACIONAL",
        style_h1
    )
    draw_p(
        margin_x,
        height - 2.78 * cm,
        header_w,
        f"Sistema: <b>{data.get('app_name','')}</b>",
        style_small
    )
    draw_p(
        margin_x,
        height - 3.08 * cm,
        header_w,
        f"Fecha/Hora emisión: <b>{data.get('issued_at','')}</b>",
        style_small
    )

    # Badge
    c.setFillColor(badge_color)
    c.roundRect(badge_x, badge_y - badge_h, badge_w, badge_h, 8, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(badge_x + 0.4 * cm, badge_y - 0.72 * cm, f"DECISIÓN: {decision}")

    # --------- Body layout ----------
    y = height - 4.2 * cm

    # Card 1: Identificación (2 columnas para más legibilidad)
    card_h = 5.2 * cm
    card(margin_x, y, width - 2*margin_x, card_h, "1. Identificación del evaluado")

    left_x = margin_x + 0.6*cm
    right_x = margin_x + (width - 2*margin_x)/2 + 0.2*cm

    row0 = y - 1.55 * cm
    draw_kv(left_x, row0, "Paciente", data.get("patient_name"))
    draw_kv(right_x, row0, "Documento", data.get("document_number"))

    row1 = y - 2.40 * cm
    draw_kv(left_x, row1, "Empresa", data.get("company") or "N/A")
    draw_kv(right_x, row1, "Tipo admisión", data.get("admission_type"))

    row2 = y - 3.25 * cm
    draw_kv(left_x, row2, "ID admisión", data.get("admission_id"), value_dx=2.6*cm)

    y = y - card_h - 0.6*cm

    # Card 2: Resumen evaluación
    card_h = 5.6 * cm
    card(margin_x, y, width - 2*margin_x, card_h, "2. Resumen de evaluación (MVP)")

    lab = data.get("lab_summary") or {"total_exams": 0, "done_exams": 0, "completed_samples": 0}
    c.setFillColor(colors.HexColor("#111827"))
    c.setFont("Helvetica", 10)
    c.drawString(
        margin_x + 0.6*cm,
        y - 1.65*cm,
        f"Laboratorio: exámenes={lab.get('total_exams',0)} | finalizados={lab.get('done_exams',0)} | muestras completadas={lab.get('completed_samples',0)}"
    )

    hs = data.get("history_summary")
    if hs:
        c.setFont("Helvetica", 10)
        c.drawString(margin_x + 0.6*cm, y - 2.40*cm, f"Historia clínica (última): {str(hs.get('created_at'))[:19]}")

        motivo = (hs.get("chief_complaint") or "").strip()[:600]
        dx = (hs.get("diagnosis") or "").strip()[:600]

        c.setFont("Helvetica-Bold", 10)
        c.drawString(margin_x + 0.6*cm, y - 3.20*cm, "Motivo:")
        hm = draw_wrapped_value(
            margin_x + 2.0*cm,
            y - 3.20*cm,
            width - 2*margin_x - 2.2*cm,
            motivo or "N/A",
            style=ParagraphStyle(
                "normal_body",
                parent=style_normal,
                textColor=colors.HexColor("#111827")
            )
        )

        c.setFont("Helvetica-Bold", 10)
        c.drawString(margin_x + 0.6*cm, y - (3.20*cm + hm + 0.35*cm), "Diagnóstico:")
        draw_wrapped_value(
            margin_x + 2.4*cm,
            y - (3.20*cm + hm + 0.35*cm),
            width - 2*margin_x - 2.6*cm,
            dx or "N/A",
            style=ParagraphStyle(
                "normal_body2",
                parent=style_normal,
                textColor=colors.HexColor("#111827")
            )
        )
    else:
        c.setFont("Helvetica", 10)
        c.drawString(margin_x + 0.6*cm, y - 2.40*cm, "Historia clínica: (no registrada)")

    y = y - card_h - 0.6*cm

    # Card 3: Decisión + recomendaciones
    card_h = 6.4 * cm
    card(margin_x, y, width - 2*margin_x, card_h, "3. Decisión y recomendaciones")

    # sub-badge
    c.setFillColor(badge_color)
    c.roundRect(margin_x + 0.6*cm, y - 1.65*cm, 6.2*cm, 0.95*cm, 8, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(margin_x + 0.95*cm, y - 1.05*cm, decision.replace("_", " "))

    # Restricciones / Observaciones con wrap
    c.setFillColor(colors.HexColor("#111827"))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(margin_x + 0.6*cm, y - 2.75*cm, "Restricciones:")

    restr = (data.get("restrictions") or "N/A").strip()[:1200]
    hr = draw_wrapped_value(
        margin_x + 2.9*cm,
        y - 2.75*cm,
        width - 2*margin_x - 3.3*cm,
        restr,
        style=ParagraphStyle("restr", parent=style_normal, textColor=colors.HexColor("#111827"))
    )

    c.setFont("Helvetica-Bold", 10)
    c.drawString(margin_x + 0.6*cm, y - (2.75*cm + hr + 0.45*cm), "Observaciones:")

    obs = (data.get("observations") or "N/A").strip()[:1200]
    draw_wrapped_value(
        margin_x + 3.2*cm,
        y - (2.75*cm + hr + 0.45*cm),
        width - 2*margin_x - 3.6*cm,
        obs,
        style=ParagraphStyle("obs", parent=style_normal, textColor=colors.HexColor("#111827"))
    )

    # Footer
    c.setFillColor(colors.HexColor("#6B7280"))
    c.setFont("Helvetica", 9)
    c.drawString(margin_x, 1.8*cm, f"Médico/Responsable: {data.get('doctor_name','No especificado')}")
    c.drawString(margin_x, 1.3*cm, "Documento generado automáticamente (MVP) para fines académicos.")

    c.showPage()
    c.save()

# ------------------------------------------------------------
# Sesión simulada
# ------------------------------------------------------------
if "current_user_id" not in st.session_state:
    st.session_state.current_user_id = None
if "current_user_name" not in st.session_state:
    st.session_state.current_user_name = "No seleccionado"

st.sidebar.subheader("Sesión (simulada)")
users = db_get_users()
if users:
    labels = ["— Seleccionar —"] + [f"{u['full_name']} (@{u['username']})" for u in users]
    map_id = {f"{u['full_name']} (@{u['username']})": u["id"] for u in users}
    map_name = {f"{u['full_name']} (@{u['username']})": u["full_name"] for u in users}
    selected = st.sidebar.selectbox("Usuario activo", labels)
    st.session_state.current_user_id = map_id.get(selected)
    st.session_state.current_user_name = map_name.get(selected, "No seleccionado")
else:
    st.sidebar.warning("No hay usuarios activos en la tabla users.")
    st.session_state.current_user_id = None

# ------------------------------------------------------------
# 1) Seleccionar admisión
# ------------------------------------------------------------
st.subheader("1) Seleccionar admisión")
search = st.text_input("Buscar por DNI / nombre / tipo / estado", placeholder="Ej: 74859632 o Juan Perez")
admissions = db_list_admissions(search, limit=50)

if not admissions:
    st.info("No hay admisiones. Crea una en el módulo Admisiones.")
    st.stop()

st.dataframe(pd.DataFrame(admissions), use_container_width=True, hide_index=True)

adm_labels = []
adm_map = {}
adm_data_map = {}
for a in admissions:
    label = f"{a['document_number']} | {a['patient']} | {a['admission_type']} | {a['status']} | {str(a['created_at'])[:19]}"
    adm_labels.append(label)
    adm_map[label] = a["admission_id"]
    adm_data_map[a["admission_id"]] = a

selected_label = st.selectbox("Elegir admisión", adm_labels)
selected_admission_id = adm_map[selected_label]
adm = adm_data_map[selected_admission_id]

log_event(
    st.session_state.get("user_id"),
    action="READ",
    entity="admissions",
    entity_id=selected_admission_id,
    details={"from": "concepto_aptitud_select_admission"}
)

# ------------------------------------------------------------
# Contexto: Resúmenes
# ------------------------------------------------------------
st.divider()
col1, col2 = st.columns([1.2, 0.8], gap="large")

with col1:
    st.subheader("2) Resumen de soporte (para decisión)")
    history = db_get_latest_history_summary(selected_admission_id)
    lab = db_get_lab_summary(selected_admission_id)

    st.markdown("**Laboratorio (resumen):**")
    st.write(lab)

    st.markdown("**Historia clínica (última, si existe):**")
    if history:
        st.write({
            "chief_complaint": history.get("chief_complaint"),
            "diagnosis": history.get("diagnosis"),
            "created_at": str(history.get("created_at"))[:19]
        })
    else:
        st.info("Aún no hay historia clínica registrada para esta admisión.")

with col2:
    st.subheader("3) Certificado actual (si existe)")
    existing = db_get_existing_certificate(selected_admission_id)
    if existing:
        st.success("Ya existe un concepto emitido para esta admisión. Puedes actualizarlo (se re-emite PDF).")
        st.write({
            "decision": existing["decision"],
            "issued_at": str(existing["issued_at"])[:19],
            "pdf_url": existing["pdf_url"]
        })
    else:
        st.info("No existe concepto de aptitud para esta admisión (aún).")

# ------------------------------------------------------------
# 4) Emitir concepto + generar PDF
# ------------------------------------------------------------
st.divider()
st.subheader("4) Emitir concepto de aptitud + PDF")

with st.form("form_fitness", clear_on_submit=False):
    decision = st.selectbox("Decisión", ["APTO", "NO_APTO", "APTO_CON_RESTRICCIONES"], index=0)

    restrictions = st.text_area(
        "Restricciones (solo si aplica)",
        placeholder="Ej: Evitar trabajo en altura, rotación de turnos, peso máximo 10kg",
        height=80
    )

    observations = st.text_area(
        "Observaciones",
        placeholder="Ej: Control anual, derivación a especialista, recomendaciones generales",
        height=80
    )

    submit = st.form_submit_button("Emitir concepto y generar PDF", type="primary")

if submit:
    if decision == "APTO_CON_RESTRICCIONES" and not restrictions.strip():
        st.error("Si seleccionas APTO_CON_RESTRICCIONES, debes escribir restricciones.")
        st.stop()

    issued_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    patient_slug = safe_filename(adm.get("patient") or "")
    doc_slug = safe_filename(adm.get("document_number") or "")
    file_name = f"concepto_aptitud_{doc_slug}_{patient_slug}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    file_path = os.path.join(STORAGE_DIR, file_name)

    pdf_data = {
        "app_name": APP_NAME,
        "issued_at": issued_at,
        "patient_name": adm.get("patient"),
        "document_number": adm.get("document_number"),
        "company": adm.get("company") or "N/A",
        "admission_type": adm.get("admission_type"),
        "admission_id": selected_admission_id,
        "lab_summary": lab,
        "history_summary": history,
        "decision": decision,
        "restrictions": restrictions.strip() or None,
        "observations": observations.strip() or None,
        "doctor_name": st.session_state.current_user_name
    }

    try:
        generate_pdf(file_path, pdf_data)
    except Exception as e:
        st.error("No se pudo generar el PDF.")
        st.exception(e)
        st.stop()

    cert_id, op = db_upsert_certificate(
        admission_id=selected_admission_id,
        doctor_id=st.session_state.current_user_id,
        decision=decision,
        restrictions=restrictions.strip() or None,
        observations=observations.strip() or None,
        pdf_url=file_path
    )

    log_event(
        st.session_state.get("user_id"),
        action=op,
        entity="fitness_certificates",
        entity_id=cert_id,
        details={
            "admission_id": selected_admission_id,
            "decision": decision,
            "pdf_url": file_path
        }
    )

    st.success(f"Concepto emitido correctamente ({op}). PDF generado y guardado.")


        # ------------- NOTIFICACIÓN n8n (Telegram) -------------
    # Construimos un texto listo para Telegram (compatibilidad con tu flujo actual que usa {{$json.text}})
    decision_label = decision.replace("_", " ")
    text_msg = (
        f"🩺 *Nuevo Concepto de Aptitud Emitido*\n\n"
        f"👤 Paciente: {adm.get('patient')}\n"
        f"🪪 Documento: {adm.get('document_number')}\n"
        f"🏢 Empresa: {adm.get('company') or 'N/A'}\n"
        f"📌 Decisión: *{decision_label}*\n"
        f"🕒 Fecha: {issued_at}\n"
        f"👨‍⚕️ Médico: {st.session_state.current_user_name}\n"
        f"🆔 Admisión: {selected_admission_id}\n"
        f"📄 PDF: {file_path}"
    )

    payload_n8n = {
        # Para tu nodo Telegram actual:
        "text": text_msg,

        # Datos estructurados por si luego quieres mejorar el Set node:
        "admission_id": selected_admission_id,
        "certificate_id": cert_id,
        "operation": op,  # CREATE o UPDATE
        "issued_at": issued_at,
        "patient": adm.get("patient"),
        "document_number": adm.get("document_number"),
        "company": adm.get("company") or None,
        "admission_type": adm.get("admission_type"),
        "decision": decision,
        "doctor_name": st.session_state.current_user_name,
        "pdf_url": file_path,
    }

    ok, resp = send_concepto_aptitud(payload_n8n)
    if not ok:
        # No frenes el flujo si falló la notificación; solo avisa y audita
        st.warning(f"Concepto emitido, pero falló notificación Telegram (n8n): {resp}")

        log_event(
            st.session_state.get("user_id"),
            action="ERROR",
            entity="n8n_webhook",
            entity_id=None,
            details={
                "where": "concepto_aptitud",
                "admission_id": selected_admission_id,
                "error": resp
            }
        )


    with open(file_path, "rb") as f:
        st.download_button(
            label="Descargar PDF",
            data=f,
            file_name=file_name,
            mime="application/pdf"
        )

    st.caption(f"PDF guardado en: {file_path}")
