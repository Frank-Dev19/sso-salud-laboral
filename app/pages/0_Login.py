# app/pages/0_Login.py
import streamlit as st

from core.config import APP_NAME
from core.auth_service import authenticate
from core.audit_service import log_event

st.set_page_config(page_title=f"{APP_NAME} - Login", layout="centered")
st.title("Iniciar sesión")
st.caption("Acceso al sistema")

# Si ya está logueado, mostrar estado
if st.session_state.get("auth_user"):
    u = st.session_state["auth_user"]
    st.success(f"Sesión activa: {u['full_name']} ({u['role_name']})")
    if st.button("Cerrar sesión", type="secondary"):
        log_event(
            st.session_state.get("user_id"),
            action="LOGOUT",
            entity="auth",
            entity_id=None,
            details={"from": "login_page"},
        )
        st.session_state["auth_user"] = None
        st.session_state["user_id"] = None
        st.session_state["user_name"] = None
        st.session_state["role_name"] = None
        st.rerun()
    st.stop()

with st.form("login_form"):
    login = st.text_input("Usuario o email", placeholder="Ej: admin o admin@correo.com")
    password = st.text_input("Contraseña", type="password")
    submit = st.form_submit_button("Ingresar", type="primary")

if submit:
    user = authenticate(login, password)
    if not user:
        st.error("Credenciales inválidas.")
        st.stop()

    # Guardar sesión
    st.session_state["auth_user"] = {
        "id": user.id,
        "full_name": user.full_name,
        "username": user.username,
        "email": user.email,
        "role_name": user.role_name,
    }
    st.session_state["user_id"] = user.id
    st.session_state["user_name"] = user.full_name
    st.session_state["role_name"] = user.role_name

    log_event(
        user.id,
        action="LOGIN",
        entity="auth",
        entity_id=None,
        details={"from": "login_page"},
    )

    st.success("Login correcto. Redirigiendo…")
    st.rerun()
