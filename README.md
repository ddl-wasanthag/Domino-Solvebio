# QuartzBio Data Browser

A Streamlit application that runs inside Domino and lets each viewer browse their own QuartzBio/SolveBio data. It uses Domino's **Extended Identity Propagation** to retrieve the viewer's personal QuartzBio token automatically — no shared service account, no manual token entry in normal operation.

## About QuartzBio / SolveBio

[QuartzBio](https://www.quartz.bio) (formerly SolveBio) is a biomedical data platform that provides curated, analysis-ready genomic and clinical datasets. It is widely used in pharmaceutical and life sciences organizations to access reference databases, variant annotations, and proprietary internal datasets through a unified API.

This app is particularly useful for **Domino app viewers** who have a QuartzBio account: it securely reads each viewer's own QuartzBio credentials from their personal Domino environment variables and uses them to connect to the QuartzBio API on their behalf. This means:

- Each viewer sees only the vaults and datasets they are personally authorized to access in QuartzBio
- No shared service account or credential is needed — the app never holds anyone else's token
- Viewers can explore and query their QuartzBio data directly from within Domino, without leaving the platform or managing API connections manually

---

## Architecture

```
Browser (viewer)
      │
      │  HTTPS — WebSocket upgrade
      ▼
Domino App Proxy
      │
      │  Injects identity headers:
      │    Authorization: Bearer <viewer-access-token>
      │    domino-username: <username>
      ▼
Streamlit App (app.py, port 8888)
      │
      ├─► Domino REST API  (/v4/users/environmentVariables)
      │     Uses viewer's access token to fetch their env vars
      │     Extracts SOLVEBIO_ACCESS_TOKEN / QUARTZBIO_TOKEN / etc.
      │
      └─► QuartzBio EDP  (your-org.api.quartz.bio)
            Authenticated with viewer's QuartzBio token via solvebio client
            Lists vaults → datasets → queries records
```

### Key components

| File | Purpose |
|---|---|
| `app.py` | Single-file Streamlit app — identity resolution, Domino API calls, QuartzBio browsing UI |
| `app.sh` | Startup script — runs `streamlit` on port 8888 bound to all interfaces |
| `requirements.txt` | Python dependencies |

---

## Domino App Identity Features

Domino offers three levels of identity propagation for Apps. This application uses all three layers in a complementary way.

### 1. Basic Identity — `domino-username` header

**What it is**: The simplest level. Domino injects the viewer's username as a plain HTTP header (`domino-username`) with every request. It is not cryptographically verified.

**How this app uses it**: `get_viewer_username()` reads this header to display the viewer's name in the UI (`Viewer: **username**`). It is used for display only — never for authorization.

```
domino-username: jsmith
```

**Domino config**: Enabled by default on all Domino apps. No extra configuration needed.

---

### 2. Enhanced Identity — signed JWT in `Authorization` header

**What it is**: When the `SecureIdentityPropagationToAppsEnabled` feature flag is active, Domino injects a cryptographically signed JWT (RS256, issued by Keycloak) into the `Authorization: Bearer <jwt>` header. The token payload contains:

```json
{
  "sub": "66d9fc7a538b60bef7c02c9c",
  "preferred_username": "jsmith",
  "email": "jsmith@example.com",
  "given_name": "Jane",
  "family_name": "Smith"
}
```

**How this app uses it**: The `get_viewer_headers()` helper reads `st.context.headers` (Streamlit ≥ 1.37) to access all incoming HTTP headers, including `Authorization`. The debug expander surfaces these headers so you can verify the JWT is arriving.

**Domino config**: Requires the `SecureIdentityPropagationToAppsEnabled` platform feature flag. Set in **App Settings → Security → Identity → Enhanced**.

---

### 3. Extended Identity — viewer's Domino access token

**What it is**: The most powerful level. Instead of a read-only JWT, Domino injects the viewer's actual Domino access token as the Bearer token. This token carries the viewer's full API permissions and can be used to call Domino REST API endpoints on their behalf — including fetching their personal environment variables.

**How this app uses it** (the core flow):

```
Step 1 — get_viewer_api_token()
         Reads Authorization: Bearer <token> from incoming headers

Step 2 — fetch_user_env_vars(token)
         GET /v4/users/environmentVariables
         Authorization: Bearer <viewer-token>
         → returns viewer's personal env vars

Step 3 — find_quartzbio_token(env_vars)
         Looks for: SOLVEBIO_ACCESS_TOKEN, QUARTZBIO_ACCESS_TOKEN,
                    QUARTZBIO_TOKEN, SOLVEBIO_TOKEN, QB_TOKEN

Step 4 — init_solvebio(qb_token)
         Authenticates solvebio client with viewer's QuartzBio token
         → viewer sees only their own QuartzBio vaults and datasets
```

**Why this matters**: Each viewer's QuartzBio token is stored in *their own* Domino environment variables. The app never holds a shared credential — it fetches the right token for whoever is viewing at that moment. If a viewer does not have a QuartzBio token set, the app prompts them to add one.

**Domino config**: Requires:
1. The `SecureIdentityPropagationToAppsEnabled` feature flag enabled (platform admin)
2. App configured for **Extended Identity** in **App Settings → Security → Identity**
3. The viewer may be prompted to consent to identity propagation on first use

> **Note**: Extended Identity Propagation is available in **Domino 6.2 and later**. See the [Domino documentation](https://docs.dominodatalab.com/en/cloud/user_guide/cb9195/app-security-and-identity/#_enhanced_identity_propagation) for full details on configuring App Security and Identity.

---

## Streamlit Header Access

Streamlit does not expose a standard HTTP request object. This app reads incoming headers using two approaches in order of preference:

```python
# Primary: Streamlit >= 1.37
st.context.headers

# Fallback: older Streamlit versions
streamlit.web.server.websocket_headers._get_websocket_headers()
```

Both give access to the headers from the WebSocket upgrade request, which is where Domino injects its identity headers.

---

## Setup

### Prerequisites

- Domino instance with `SecureIdentityPropagationToAppsEnabled` feature flag active
- App configured for **Extended Identity** propagation
- Each viewer has one of the following env vars set in their Domino profile:
  - `SOLVEBIO_ACCESS_TOKEN`
  - `QUARTZBIO_ACCESS_TOKEN`
  - `QUARTZBIO_TOKEN`
  - `SOLVEBIO_TOKEN`
  - `QB_TOKEN`

### Running locally (development)

```bash
pip install -r requirements.txt
streamlit run app.py
```

When running locally, Domino headers are not present. The app will prompt for a manual Domino API key (to call `/v4/users/environmentVariables`) and a QuartzBio token as fallback.

### Deploying to Domino

1. Publish the app with `app.sh` as the start script
2. In **App Settings → Security → Identity**, select **Extended**
3. Ensure viewers have their QuartzBio token stored in their Domino environment variables
4. Set the following **Domino Environment Variables** on the App or Project:

| Variable | Description | Example |
|---|---|---|
| `DOMINO_API_HOST` | Base URL of your Domino deployment | `https://mycompany.cs.domino.tech` |
| `QUARTZBIO_API_HOST` | QuartzBio EDP API base URL | `https://your-org.api.quartz.bio` |

   These can be set under **Project Settings → Environment Variables** or at the App level. If not set, the app falls back to default values baked into the code.

---

## Debugging

The app includes a **"Debug: incoming headers"** expander (collapsed by default) that shows all Domino-related headers received (`domino-*`, `Authorization`, `x-domino-*`). If no headers appear, identity propagation is not reaching the app — check the App Settings and feature flag.

Once identity propagation is confirmed working, this expander can be removed from `app.py`.
