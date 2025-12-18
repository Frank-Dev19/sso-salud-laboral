import streamlit as st
from core.config import APP_NAME
from core.db import fetch_all

st.set_page_config(page_title=APP_NAME, layout="wide")
st.title(APP_NAME)

st.caption("MVP: Admisiones | Laboratorio | Historia Clínica | Concepto de Aptitud | Auditoría")

st.subheader("Conexión a Base de Datos (test)")
try:
    roles = fetch_all("SELECT name, description FROM roles ORDER BY name;")
    st.success("Conectado a PostgreSQL correctamente.")
    st.write("Roles cargados desde BD:")
    st.table(roles)
except Exception as e:
    st.error("Error conectando a la base de datos.")
    st.exception(e)
