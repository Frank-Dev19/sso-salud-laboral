# app/core/auth_guard.py
import streamlit as st

def require_login():
    user = st.session_state.get("auth_user")
    if not user:
        st.warning("Debes iniciar sesión para continuar.")
        st.page_link("pages/0_Login.py", label="Ir a Login", icon="🔐")
        st.stop()
    return user

def require_roles(allowed_roles: list[str]):
    user = require_login()
    role = (user.get("role_name") or "").strip()
    if role not in allowed_roles:
        st.error("No tienes permisos para acceder a este módulo.")
        st.stop()
    return user
