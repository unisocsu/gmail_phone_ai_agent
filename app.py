import json
import os
import tempfile
from pathlib import Path

from flask import Flask, redirect, request, session, jsonify
from google_auth_oauthlib.flow import Flow

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY")
if not app.secret_key:
    raise RuntimeError("חסר משתנה הסביבה FLASK_SECRET_KEY")

# Google OAuth scopes. Chat API access may also require configuring a Chat app
# in Google Cloud; OAuth approval alone does not create that app.
GOOGLE_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/chat.messages.readonly",
    "https://www.googleapis.com/auth/chat.messages.create",
]

TOKEN_STORE_PATH = Path(os.environ.get("GOOGLE_TOKEN_PATH", "/tmp/google_oauth_token.json"))
SUCCESS_URL = os.environ.get(
    "OAUTH_SUCCESS_URL",
    "https://unisocsu.github.io/gmail_phone_ai_agent/"
)


def oauth_redirect_uri():
    configured = os.environ.get("GOOGLE_REDIRECT_URI")
    if configured:
        return configured.rstrip("/")
    render_url = os.environ.get("RENDER_EXTERNAL_URL")
    if render_url:
        return render_url.rstrip("/") + "/oauth/google/callback"
    raise RuntimeError("חסר GOOGLE_REDIRECT_URI או RENDER_EXTERNAL_URL")


def google_client_config():
    client_id = os.environ.get("GOOGLE_CLIENT_ID")
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise RuntimeError("חסרים GOOGLE_CLIENT_ID או GOOGLE_CLIENT_SECRET")
    return {
        "web": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [oauth_redirect_uri()],
        }
    }


@app.get("/")
def home():
    return "השרת פעיל", 200


@app.get("/health")
def health():
    return jsonify({"status": "ok"}), 200


@app.get("/oauth/google/start")
def google_oauth_start():
    try:
        flow = Flow.from_client_config(
            google_client_config(),
            scopes=GOOGLE_SCOPES,
            redirect_uri=oauth_redirect_uri(),
        )
        authorization_url, state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
        )
        session["google_oauth_state"] = state
        return redirect(authorization_url)
    except Exception as exc:
        app.logger.exception("Google OAuth start failed")
        return jsonify({"error": "oauth_setup_failed", "detail": str(exc)}), 500


@app.get("/oauth/google/callback")
def google_oauth_callback():
    expected_state = session.pop("google_oauth_state", None)
    received_state = request.args.get("state")
    if not expected_state or not received_state or expected_state != received_state:
        return "בקשת ההתחברות לא אומתה. יש להתחיל את החיבור מחדש.", 400

    if request.args.get("error"):
        return "Google לא אישרה את החיבור: " + request.args.get("error", ""), 400

    code = request.args.get("code")
    if not code:
        return "לא התקבל קוד אישור מ-Google.", 400

    try:
        flow = Flow.from_client_config(
            google_client_config(),
            scopes=GOOGLE_SCOPES,
            state=expected_state,
            redirect_uri=oauth_redirect_uri(),
        )
        flow.fetch_token(code=code)
        credentials = flow.credentials

        # Temporary storage on Render. This file is lost when the instance's
        # ephemeral filesystem is replaced or the service is redeployed.
        TOKEN_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix="google-token-", suffix=".tmp",
            dir=str(TOKEN_STORE_PATH.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as token_file:
                token_file.write(credentials.to_json())
            os.chmod(temp_name, 0o600)
            os.replace(temp_name, TOKEN_STORE_PATH)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

        return redirect(SUCCESS_URL, code=302)
    except Exception:
        app.logger.exception("Google OAuth callback failed")
        return "החיבור ל-Google נכשל. בדקו את הגדרות OAuth בשרת ונסו שוב.", 500


@app.get("/oauth/google/status")
def google_oauth_status():
    return jsonify({"connected": TOKEN_STORE_PATH.is_file()}), 200


# Yemot HaMashiach integration details retained for the next development stage:
# - webhook path: /yemot
# - caller phone parameter: ApiPhone
# - legacy flow parameters included pin, menu, mail, and mode
# - responses use plain text commands such as read=..., id_list_message=...,
#   and go_to_folder=hangup
# The new smart-agent IVR flow will be implemented here after OAuth is tested.


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "10000")))
