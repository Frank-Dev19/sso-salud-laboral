# app/pages/5_Auditoria.py
import json
from datetime import datetime, time, timedelta, date

import pandas as pd
import streamlit as st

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
st.set_page_config(page_title=f"{APP_NAME} - Auditoría", layout="wide")
st.title("Auditoría (MVP)")
st.caption("Flujo: filtrar eventos → ver detalle → exportar (CSV)")


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------
ACTION_OPTIONS = ["(Todos)", "CREATE", "UPDATE", "READ", "DELETE", "LOGIN", "LOGOUT"]
ENTITY_DEFAULTS = [
    "(Todos)",
    "admissions", "appointments", "patients", "companies",
    "admission_exams", "lab_samples", "lab_results",
    "clinical_history_entries", "fitness_certificates", "audit_logs"
]

def _to_dt_start(d: date) -> datetime:
    return datetime.combine(d, time.min)

def _to_dt_end(d: date) -> datetime:
    return datetime.combine(d, time.max)

def _safe_json(obj):
    try:
        return json.dumps(obj, ensure_ascii=False, default=str)
    except Exception:
        return str(obj)

def _normalize_details(details_value):
    if details_value is None:
        return {}
    if isinstance(details_value, dict):
        return details_value
    if isinstance(details_value, str):
        try:
            return json.loads(details_value)
        except Exception:
            return {"raw": details_value}
    return {"raw": str(details_value)}

def _as_uuid_text(x):
    return str(x) if x is not None else ""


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

def db_get_distinct_entities():
    rows = fetch_all("""
        SELECT DISTINCT entity
        FROM audit_logs
        WHERE entity IS NOT NULL
        ORDER BY entity;
    """)
    return [r["entity"] for r in rows] if rows else []

def db_get_distinct_actions():
    rows = fetch_all("""
        SELECT DISTINCT action
        FROM audit_logs
        WHERE action IS NOT NULL
        ORDER BY action;
    """)
    return [r["action"] for r in rows] if rows else []

def db_list_audit_logs(
    date_from: datetime,
    date_to: datetime,
    user_id: str | None = None,
    action: str | None = None,
    entity: str | None = None,
    text_search: str | None = None,
    limit: int = 200,
    offset: int = 0
):
    """
    text_search: busca en entity_id y en details (jsonb::text).
    """
    # IMPORTANTÍSIMO: SIEMPRE prefijar con alias al.*
    where = ["al.created_at >= %s", "al.created_at <= %s"]
    params = [date_from, date_to]

    if user_id:
        where.append("al.user_id = %s")
        params.append(user_id)

    if action:
        where.append("al.action = %s")
        params.append(action)

    if entity:
        where.append("al.entity = %s")
        params.append(entity)

    if text_search and text_search.strip():
        q = f"%{text_search.strip()}%"
        where.append("(CAST(al.entity_id AS TEXT) ILIKE %s OR CAST(al.details AS TEXT) ILIKE %s)")
        params.extend([q, q])

    where_sql = " AND ".join(where)

    rows = fetch_all(f"""
        SELECT
          al.id,
          al.created_at,
          al.ip_address,
          al.action,
          al.entity,
          al.entity_id,
          al.user_id,
          u.full_name AS user_full_name,
          u.username  AS user_username,
          al.details
        FROM audit_logs al
        LEFT JOIN users u ON u.id = al.user_id
        WHERE {where_sql}
        ORDER BY al.created_at DESC
        LIMIT %s OFFSET %s;
    """, tuple(params + [limit, offset]))

    return rows

def db_count_audit_logs(
    date_from: datetime,
    date_to: datetime,
    user_id: str | None = None,
    action: str | None = None,
    entity: str | None = None,
    text_search: str | None = None
):
    # IMPORTANTÍSIMO: SIEMPRE prefijar con alias al.*
    where = ["al.created_at >= %s", "al.created_at <= %s"]
    params = [date_from, date_to]

    if user_id:
        where.append("al.user_id = %s")
        params.append(user_id)

    if action:
        where.append("al.action = %s")
        params.append(action)

    if entity:
        where.append("al.entity = %s")
        params.append(entity)

    if text_search and text_search.strip():
        q = f"%{text_search.strip()}%"
        where.append("(CAST(al.entity_id AS TEXT) ILIKE %s OR CAST(al.details AS TEXT) ILIKE %s)")
        params.extend([q, q])

    where_sql = " AND ".join(where)

    rows = fetch_all(f"""
        SELECT COUNT(*)::int AS total
        FROM audit_logs al
        WHERE {where_sql};
    """, tuple(params))

    return rows[0]["total"] if rows else 0


# ------------------------------------------------------------
# Sesión simulada
# ------------------------------------------------------------
if "current_user_id" not in st.session_state:
    st.session_state.current_user_id = None
if "current_user_name" not in st.session_state:
    st.session_state.current_user_name = "No seleccionado"

st.sidebar.subheader("Sesión (simulada)")
users = db_get_users()
map_id = {}
map_name = {}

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
    st.session_state.current_user_name = "No seleccionado"


# ------------------------------------------------------------
# Filtros
# ------------------------------------------------------------
st.subheader("1) Filtros")

today = date.today()
default_from = today - timedelta(days=7)
default_to = today

colf1, colf2, colf3, colf4 = st.columns([1, 1, 1, 1], gap="large")

with colf1:
    d_from = st.date_input("Desde", value=default_from)
with colf2:
    d_to = st.date_input("Hasta", value=default_to)

distinct_entities = db_get_distinct_entities()
distinct_actions = db_get_distinct_actions()

entities = ["(Todos)"] + (distinct_entities if distinct_entities else ENTITY_DEFAULTS[1:])
actions = ["(Todos)"] + (distinct_actions if distinct_actions else ACTION_OPTIONS[1:])

with colf3:
    action_sel = st.selectbox("Acción", actions, index=0)
with colf4:
    entity_sel = st.selectbox("Entidad", entities, index=0)

colf5, colf6, colf7 = st.columns([1.4, 1, 0.6], gap="large")

with colf5:
    text_search = st.text_input(
        "Buscar en details / entity_id",
        placeholder="Ej: admission_id | decision | pdf_url | 4737..."
    )

with colf6:
    user_filter_labels = ["(Todos)"] + [f"{u['full_name']} (@{u['username']})" for u in users] if users else ["(Todos)"]
    user_sel = st.selectbox("Usuario", user_filter_labels, index=0)

with colf7:
    page_size = st.selectbox("Registros", [50, 100, 200, 500], index=2)

user_id_filter = None
if users and user_sel != "(Todos)":
    user_id_filter = map_id.get(user_sel)

action_filter = None if action_sel == "(Todos)" else action_sel
entity_filter = None if entity_sel == "(Todos)" else entity_sel

date_from = _to_dt_start(d_from)
date_to = _to_dt_end(d_to)

if "audit_offset" not in st.session_state:
    st.session_state.audit_offset = 0

nav1, nav2, nav3 = st.columns([0.2, 0.2, 0.6])
with nav1:
    if st.button("⬅️ Anterior", use_container_width=True):
        st.session_state.audit_offset = max(0, st.session_state.audit_offset - page_size)
with nav2:
    if st.button("Siguiente ➡️", use_container_width=True):
        st.session_state.audit_offset = st.session_state.audit_offset + page_size

total = db_count_audit_logs(
    date_from=date_from,
    date_to=date_to,
    user_id=user_id_filter,
    action=action_filter,
    entity=entity_filter,
    text_search=text_search,
)

offset = st.session_state.audit_offset
offset = min(offset, max(0, (total // page_size) * page_size)) if total else 0
st.session_state.audit_offset = offset

with nav3:
    st.markdown(
        f"**Total:** {total} &nbsp;&nbsp;|&nbsp;&nbsp; **Mostrando:** {offset + 1 if total else 0} - {min(offset + page_size, total)}"
    )

# Registrar auditoría de lectura del módulo
log_event(
    st.session_state.get("user_id"),
    action="READ",
    entity="audit_logs",
    entity_id=None,
    details={
        "from": "auditoria_module",
        "filters": {
            "date_from": str(date_from),
            "date_to": str(date_to),
            "user_id": user_id_filter,
            "action": action_filter,
            "entity": entity_filter,
            "text_search": text_search or ""
        },
        "page": {"limit": page_size, "offset": offset}
    }
)

# ------------------------------------------------------------
# Listado
# ------------------------------------------------------------
st.divider()
st.subheader("2) Eventos")

rows = db_list_audit_logs(
    date_from=date_from,
    date_to=date_to,
    user_id=user_id_filter,
    action=action_filter,
    entity=entity_filter,
    text_search=text_search,
    limit=page_size,
    offset=offset,
)

if not rows:
    st.info("No hay eventos con los filtros seleccionados.")
    st.stop()

df = pd.DataFrame(rows).copy()

df["usuario"] = df.apply(
    lambda r: f"{r.get('user_full_name') or '—'} (@{r.get('user_username') or '—'})",
    axis=1
)
df["fecha"] = df["created_at"].astype(str).str.slice(0, 19)
df["entity_id"] = df["entity_id"].apply(_as_uuid_text)
df["details_preview"] = df["details"].apply(lambda d: _safe_json(_normalize_details(d))[:180])

show_cols = ["fecha", "usuario", "action", "entity", "entity_id", "ip_address", "details_preview"]
df_show = df[show_cols].rename(columns={
    "action": "acción",
    "entity": "entidad",
    "entity_id": "id_entidad",
    "ip_address": "ip",
    "details_preview": "details (preview)"
})

st.dataframe(df_show, use_container_width=True, hide_index=True)

csv = df_show.to_csv(index=False).encode("utf-8")
st.download_button(
    "Descargar CSV (vista actual)",
    data=csv,
    file_name=f"audit_logs_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
    mime="text/csv"
)

# ------------------------------------------------------------
# Detalle
# ------------------------------------------------------------
st.divider()
st.subheader("3) Ver detalle de un evento")

event_options = []
event_map = {}
for r in rows:
    label = (
        f"{str(r['created_at'])[:19]} | {r.get('action')} | {r.get('entity')} | "
        f"{str(r.get('entity_id') or '')[:8]} | {str(r.get('id'))[:8]}"
    )
    event_options.append(label)
    event_map[label] = r

selected_event_label = st.selectbox("Selecciona un evento", event_options)
ev = event_map[selected_event_label]

left, right = st.columns([1, 1], gap="large")

with left:
    st.markdown("**Metadatos**")
    st.write({
        "id": ev.get("id"),
        "created_at": str(ev.get("created_at"))[:19],
        "user": f"{ev.get('user_full_name') or '—'} (@{ev.get('user_username') or '—'})",
        "user_id": ev.get("user_id"),
        "action": ev.get("action"),
        "entity": ev.get("entity"),
        "entity_id": ev.get("entity_id"),
        "ip_address": ev.get("ip_address") or "N/A",
    })

with right:
    st.markdown("**Details (JSON)**")
    st.json(_normalize_details(ev.get("details")))

st.caption("Tip: usa la búsqueda para encontrar admission_id, decision, pdf_url, etc.")
