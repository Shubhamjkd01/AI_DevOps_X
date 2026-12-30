import json
import os

import pandas as pd
import requests
import streamlit as st

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MEMORY_FILE = os.path.join(BASE_DIR, "episodic_patch_memory.json")
MASTERY_FILE = os.path.join(BASE_DIR, "mastery_scores.json")
HOT_ZONES_FILE = os.path.join(BASE_DIR, "hot_zones.json")
FAILURE_PATTERNS_FILE = os.path.join(BASE_DIR, "failure_patterns.json")
ENV_META_FILE = os.path.join(BASE_DIR, "env_metadata.json")


def load_json(filepath, default_value):
    if not os.path.exists(filepath):
        return default_value
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default_value


st.set_page_config(page_title="AI_DevOps_X Dashboard", layout="wide")
st.title("AI_DevOps_X")
st.caption("Local status and recorded runtime data. No simulated metrics.")

# 1. Live Backend Health
st.subheader("Backend Health")
backend_url = st.text_input("Backend URL", value=os.getenv("BACKEND_URL", "http://localhost:7860")).rstrip("/")
st.button("Refresh /health")
try:
    resp = requests.get(f"{backend_url}/health", timeout=3)
    if resp.status_code == 200:
        data = resp.json()
        c1, c2, c3 = st.columns(3)
        c1.metric("Status", data.get("status", "unknown"))
        c2.metric("Primary Model", data.get("primary_model", "unknown"))
        c3.metric("Last Model Used", data.get("model_used", "unknown"))
    else:
        st.warning(f"Backend returned HTTP {resp.status_code}: {resp.text}")
except Exception as e:
    st.info(f"Backend unreachable at {backend_url}/health ({e})")

st.divider()

# 2. Episodic Patch Memory (real file)
st.subheader("Recorded Patches")
memory = load_json(MEMORY_FILE, [])
if memory:
    total = len(memory)
    accepted = sum(1 for entry in memory if entry.get("accepted", False))
    rate = f"{(accepted / total) * 100:.1f}%" if total else "N/A"
    m1, m2, m3 = st.columns(3)
    m1.metric("Total Recorded", total)
    m2.metric("Accepted", accepted)
    m3.metric("Acceptance Rate", rate)

    rows = [
        {
            "failure_category": entry.get("failure_category", ""),
            "error": entry.get("error", ""),
            "reward": entry.get("reward", 0.0),
            "accepted": entry.get("accepted", False),
            "model_used": entry.get("model_used", ""),
            "pr_url": entry.get("pr_url", ""),
        }
        for entry in reversed(memory)
    ]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
else:
    st.info("No patch records yet (episodic_patch_memory.json not found or empty).")

st.divider()

# 3. Mastery Scores & Hot Zones (real files)
col_left, col_right = st.columns(2)

with col_left:
    st.subheader("Category Mastery Scores")
    mastery = load_json(MASTERY_FILE, {})
    if mastery:
        mastery_df = pd.DataFrame(
            [{"category": k, "score": v} for k, v in mastery.items()]
        )
        st.dataframe(mastery_df, use_container_width=True, hide_index=True)
    else:
        st.info("No mastery scores recorded yet (mastery_scores.json not found).")

with col_right:
    st.subheader("Hot Zones (File Failure Counts)")
    hot_zones = load_json(HOT_ZONES_FILE, {})
    if hot_zones:
        hz_rows = [
            {"file_path": k, "failure_count": v, "hot_zone": v >= 3}
            for k, v in sorted(hot_zones.items(), key=lambda item: item[1], reverse=True)
        ]
        st.dataframe(pd.DataFrame(hz_rows), use_container_width=True, hide_index=True)
    else:
        st.info("No file failure counts recorded yet (hot_zones.json not found).")

st.divider()

# 4. Logged Failures (real files)
st.subheader("Logged Pipeline Failures")
failure_patterns = load_json(FAILURE_PATTERNS_FILE, [])
env_meta = load_json(ENV_META_FILE, {})
if env_meta:
    e1, e2, e3 = st.columns(3)
    e1.metric("Issues Today", env_meta.get("issues_today", 0))
    e2.metric("Total Bugs Found", env_meta.get("total_bugs_found", 0))
    e3.metric("Last Issue Date", env_meta.get("last_issue_date", "N/A") or "N/A")

if failure_patterns:
    st.dataframe(pd.DataFrame(failure_patterns), use_container_width=True, hide_index=True)
else:
    st.info("No failure patterns logged yet (failure_patterns.json not found or empty).")

st.divider()

st.caption(
    "Limitations: Python fixes only run AST/py_compile syntax checks and regex safety checks; "
    "other files only require non-empty content. No automated regression tests, Docker sandbox "
    "execution, Slack/email alerts, or auto-merge are performed."
)
