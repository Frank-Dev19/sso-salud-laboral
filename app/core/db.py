# app/core/db.py
import psycopg2
import psycopg2.extras
import streamlit as st
from .config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD, DB_SCHEMA

@st.cache_resource
def get_conn():
    conn = psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
    )
    # Fija schema por defecto
    with conn.cursor() as cur:
        cur.execute(f"SET search_path TO {DB_SCHEMA}, public;")
    conn.commit()
    return conn

def fetch_all(sql: str, params=None):
    conn = get_conn()
    # Si por cualquier motivo quedó cerrada, recrearla
    if getattr(conn, "closed", 0) != 0:
        get_conn.clear()
        conn = get_conn()

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, params)
        return cur.fetchall()

def execute(sql: str, params=None):
    conn = get_conn()
    # Si por cualquier motivo quedó cerrada, recrearla
    if getattr(conn, "closed", 0) != 0:
        get_conn.clear()
        conn = get_conn()

    with conn.cursor() as cur:
        cur.execute(sql, params)
    conn.commit()
