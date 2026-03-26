"""
Domino App: QuartzBio Data Browser
- Fetches viewer's Domino token via Extended Identity Propagation
- Uses token to retrieve viewer's env vars from Domino API
- Authenticates to QuartzBio EDP using the official solvebio client
"""

import requests
import streamlit as st
import pandas as pd
import urllib3
import solvebio

# Suppress SSL warnings for internal Domino communication
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ── Constants ──────────────────────────────────────────────────────────────────
# These should be set as Domino Environment Variables on the App/Project:
#   DOMINO_API_HOST     — the base URL of your Domino deployment
#   QUARTZBIO_API_HOST  — the QuartzBio EDP API base URL
import os
DOMINO_API_HOST      = os.getenv("DOMINO_API_HOST", "https://your-domino-instance.cs.domino.tech")
QUARTZBIO_API_HOST   = os.getenv("QUARTZBIO_API_HOST", "https://your-org.api.quartz.bio")

# Possible env var names the user might store their QuartzBio token under
QUARTZBIO_TOKEN_NAMES = [
    "SOLVEBIO_ACCESS_TOKEN",
    "QUARTZBIO_ACCESS_TOKEN",
    "QUARTZBIO_TOKEN",
    "SOLVEBIO_TOKEN",
    "QB_TOKEN",
]


# ── Domino helpers ─────────────────────────────────────────────────────────────

def get_viewer_username() -> str | None:
    headers = get_viewer_headers()
    return headers.get("domino-username") or headers.get("Domino-Username") or None


def get_viewer_headers() -> dict:
    """Return the incoming HTTP headers from the viewer's request."""
    try:
        return dict(st.context.headers)
    except AttributeError:
        pass
    try:
        from streamlit.web.server.websocket_headers import _get_websocket_headers
        return dict(_get_websocket_headers() or {})
    except Exception:
        return {}


def get_viewer_api_token() -> str | None:
    """Get the viewer's Domino token from the Authorization header.

    With Extended Identity Propagation, Domino injects the viewer's access
    token via 'Authorization: Bearer <token>'. This token can then call
    Domino REST APIs (e.g. /v4/users/environmentVariables) on behalf of
    the viewer.
    """
    headers = get_viewer_headers()
    auth = headers.get("Authorization") or headers.get("authorization")
    if auth and auth.startswith("Bearer "):
        return auth[7:].strip()
    return None


def fetch_user_env_vars(api_token: str) -> dict[str, str]:
    url = f"{DOMINO_API_HOST}/v4/users/environmentVariables"
    headers = {"Authorization": f"Bearer {api_token}", "Accept": "application/json"}
    resp = requests.get(url, headers=headers, timeout=10, verify=False)
    resp.raise_for_status()
    data = resp.json()
    return {v["name"]: v["value"] for v in data.get("vars", [])}


def find_quartzbio_token(env_vars: dict[str, str]) -> str | None:
    for name in QUARTZBIO_TOKEN_NAMES:
        if name in env_vars:
            return env_vars[name]
    return None


# ── QuartzBio helpers (via solvebio client) ────────────────────────────────────

def init_solvebio(token: str):
    """Configure the solvebio client for this request."""
    solvebio.login(access_token=token, api_host=QUARTZBIO_API_HOST)


def list_vaults() -> list:
    return list(solvebio.Vault.all())


def list_datasets(vault_full_path: str) -> list:
    return list(solvebio.Dataset.all(vault=vault_full_path, limit=200))


def get_dataset(dataset_full_path: str):
    return solvebio.Dataset.get_by_full_path(dataset_full_path)


def query_dataset(dataset_full_path: str, query: str = "", limit: int = 100):
    ds = solvebio.Dataset.get_by_full_path(dataset_full_path)
    return ds.query(query=query or None, limit=limit)


# ── UI helpers ─────────────────────────────────────────────────────────────────

def render_vault_browser():
    with st.spinner("Loading vaults…"):
        vaults = list_vaults()

    if not vaults:
        st.info("No vaults found for this account.")
        return

    vault_names = [v.full_path for v in vaults]
    selected_idx = st.selectbox("Select a vault", range(len(vault_names)), format_func=lambda i: vault_names[i])
    vault = vaults[selected_idx]

    if getattr(vault, "description", None):
        st.caption(vault.description)

    with st.spinner("Loading datasets…"):
        datasets = list_datasets(vault.full_path)

    if not datasets:
        st.info("No datasets found in this vault.")
        return

    st.success(f"Found {len(datasets)} dataset(s)")
    render_dataset_browser(datasets)


def render_dataset_browser(datasets: list):
    dataset_names = [getattr(d, "full_path", getattr(d, "name", str(d))) for d in datasets]
    sel = st.selectbox("Select a dataset", range(len(dataset_names)), format_func=lambda i: dataset_names[i], key="ds_select")
    ds_path = dataset_names[sel]

    with st.spinner("Loading dataset metadata…"):
        ds = get_dataset(ds_path)

    col1, col2, col3 = st.columns(3)
    col1.metric("Records", f"{getattr(ds, 'documents_count', 0):,}")
    col3.metric("Created", str(getattr(ds, "created_at", "—"))[:10])

    with st.expander("Dataset fields"):
        try:
            fields = list(ds.fields())
            col2.metric("Fields", len(fields))
            if fields:
                st.dataframe(
                    pd.DataFrame([{
                        "Field": f.name,
                        "Type": getattr(f, "data_type", "—"),
                        "Description": getattr(f, "description", ""),
                    } for f in fields]),
                    use_container_width=True,
                )
            else:
                st.write("No field metadata available.")
        except Exception as e:
            col2.metric("Fields", "—")
            st.write(f"Could not load fields: {e}")

    st.subheader("Browse Records")
    col_q, col_l = st.columns([3, 1])
    query_str = col_q.text_input("Search query (optional, Lucene syntax)", key="qb_query")
    limit = col_l.number_input("Rows", min_value=10, max_value=1000, value=100, step=10, key="qb_limit")

    if st.button("Load Data", type="primary"):
        with st.spinner("Querying QuartzBio…"):
            results = query_dataset(ds_path, query=query_str, limit=limit)
            rows = list(results)

        total = getattr(results, "total_count", len(rows))
        st.caption(f"Showing {len(rows):,} of {total:,} total records")
        if rows:
            st.dataframe(pd.DataFrame(rows), use_container_width=True)
        else:
            st.info("No records matched your query.")


# ── Main app ───────────────────────────────────────────────────────────────────

st.set_page_config(page_title="QuartzBio Browser", page_icon="🔬", layout="wide")
st.title("🔬 QuartzBio Data Browser")

# ── Step 1: get viewer's Domino token ──────────────────────────────────────────
username = get_viewer_username()
if username:
    st.caption(f"Viewer: **{username}**")

# Debug panel — shows which Domino identity headers are present.
# Remove or hide once identity propagation is confirmed working.
with st.expander("Debug: incoming headers", expanded=False):
    incoming = get_viewer_headers()
    domino_headers = {k: (v[:20] + "…" if len(v) > 20 else v)
                      for k, v in incoming.items()
                      if any(k.lower().startswith(p) for p in ("domino", "authorization", "x-domino"))}
    if domino_headers:
        st.json(domino_headers)
    else:
        st.warning("No Domino-related headers found. Identity propagation may not be configured.")

api_token = get_viewer_api_token()

if not api_token:
    st.warning(
        "Could not retrieve a viewer token from Domino. "
        "Ensure this app is configured with **Extended Identity** propagation "
        "(App Settings → Security → Identity), and that the feature flag "
        "`SecureIdentityPropagationToAppsEnabled` is active on your Domino instance. "
        "For local testing, enter a Domino API key manually below."
    )
    api_token = st.text_input("Manual Domino API key (for local dev only)", type="password") or None

if not api_token:
    st.stop()

# ── Step 2: fetch env vars & extract QB token ──────────────────────────────────
with st.spinner("Fetching your environment variables from Domino…"):
    try:
        env_vars = fetch_user_env_vars(api_token)
    except requests.HTTPError as e:
        st.error(f"Failed to retrieve environment variables: {e}")
        st.stop()
    except Exception as e:
        st.error(f"Unexpected error fetching env vars: {e}")
        st.stop()

qb_token = find_quartzbio_token(env_vars)

if not qb_token:
    st.error(
        "No QuartzBio token found in your Domino environment variables. "
        f"Please add one of: `{'`, `'.join(QUARTZBIO_TOKEN_NAMES)}`."
    )
    manual_token = st.text_input("Enter QuartzBio token manually", type="password")
    qb_token = manual_token or None

if not qb_token:
    st.stop()

st.success("QuartzBio token loaded successfully.")

# ── Step 3: init solvebio client & browse data ─────────────────────────────────
init_solvebio(qb_token)

try:
    render_vault_browser()
except Exception as e:
    if "401" in str(e) or "auth" in str(e).lower() or "credential" in str(e).lower():
        st.error("QuartzBio token is invalid or expired. Please update it in your Domino environment variables.")
    else:
        st.error(f"Unexpected error while contacting QuartzBio: {type(e).__name__}: {e}")
