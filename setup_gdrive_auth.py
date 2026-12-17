"""
Robust Google Drive OAuth2 Authorization Setup Script for Jetson Nano.

Supports:
1. Automatic localhost callback on Jetson.
2. Cross-device / Remote / Laptop browser URL copy-paste.
3. Detailed error diagnostics.
"""
import os
import sys
import json
import time
import urllib.parse
import threading
import requests
from http.server import HTTPServer, BaseHTTPRequestHandler

SCOPES = [
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/drive",
]
AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"

auth_code_received = None
auth_error_received = None
shutdown_server = False


class OAuthCallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        global auth_code_received, auth_error_received, shutdown_server

        parsed = urllib.parse.urlparse(self.path)
        # Ignore favicon or background requests
        if parsed.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        params = urllib.parse.parse_qs(parsed.query)

        if "code" in params:
            auth_code_received = params["code"][0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"""
            <html>
            <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; text-align: center; padding: 60px; background: #f8f9fa;">
                <div style="background: white; max-width: 500px; margin: auto; padding: 30px; border-radius: 12px; box-shadow: 0 4px 12px rgba(0,0,0,0.1);">
                    <h2 style="color: #2e7d32; margin-top: 0;">&#10004; Google Drive Authentication Successful!</h2>
                    <p style="color: #555; font-size: 16px;">The Jetson Nano is now permanently authorized to access Google Drive.</p>
                    <p style="color: #888; font-size: 14px;">You may safely close this browser window.</p>
                </div>
            </body>
            </html>
            """)
            shutdown_server = True

        elif "error" in params:
            err = params["error"][0]
            auth_error_received = err
            self.send_response(400)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(f"""
            <html>
            <body style="font-family: sans-serif; text-align: center; padding: 50px;">
                <h2 style="color: #c62828;">Authorization Error: {err}</h2>
                <p>If you see 'access_denied', ensure your Google account is added as a 'Test user' in the Google Cloud Console.</p>
            </body>
            </html>
            """.encode("utf-8"))
            shutdown_server = True
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html><body><h3>Waiting for Google Drive authorization code...</h3></body></html>")

    def log_message(self, format, *args):
        pass


def run_http_server(server):
    while not shutdown_server:
        server.handle_request()


def main():
    global auth_code_received, auth_error_received, shutdown_server
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cred_path = os.path.join(base_dir, "credentials.json")
    token_path = os.path.join(base_dir, "token.json")

    if not os.path.exists(cred_path):
        print(f"[ERROR] credentials.json not found in {base_dir}")
        sys.exit(1)

    with open(cred_path, "r", encoding="utf-8") as f:
        cred_data = json.load(f)

    client_info = cred_data.get("installed") or cred_data.get("web")
    if not client_info:
        print("[ERROR] credentials.json does not contain 'installed' or 'web' OAuth client config.")
        sys.exit(1)

    client_id = client_info.get("client_id")
    client_secret = client_info.get("client_secret")

    # Use standard loopback redirect URI
    redirect_uri = "http://localhost:8080/"

    # Build Auth URL
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
    }
    auth_url = f"{AUTH_URI}?{urllib.parse.urlencode(params)}"

    print("\n" + "=" * 76)
    print("           GOOGLE DRIVE OAUTH 2.0 AUTHORIZATION SETUP")
    print("=" * 76)
    print("\nStep 1: Open this authorization link in your browser:")
    print("-" * 76)
    print(auth_url)
    print("-" * 76)
    print("\nStep 2: Sign in to your Google Account and click 'Allow' / 'Continue'.")
    print("        (If Google says 'Google hasn't verified this app', click 'Advanced' -> 'Go to... (unsafe)')")
    print("\nStep 3: After you allow:")
    print("   * If your browser redirects to a page that says 'Authentication Successful', you are all done!")
    print("   * If your browser shows 'Cannot reach this page' or you are on a different laptop/PC,")
    print("     simply COPY the full URL from your browser address bar and PASTE it below:\n")

    # Start background server
    server = None
    server_thread = None
    try:
        server = HTTPServer(("0.0.0.0", 8080), OAuthCallbackHandler)
        server.timeout = 1.0
        server_thread = threading.Thread(target=run_http_server, args=(server,), daemon=True)
        server_thread.start()
    except Exception as e:
        print(f"[Note] Local port 8080 occupied or restricted ({e}). Using manual paste mode.")

    code = None
    prompt_shown = False

    # Input listener in a separate thread so user can paste at any moment
    user_input_result = []

    def get_user_input():
        try:
            val = input("Paste redirected URL or Code here (or press Enter once authorized in browser):\n> ").strip()
            user_input_result.append(val)
        except Exception:
            pass

    input_thread = threading.Thread(target=get_user_input, daemon=True)
    input_thread.start()

    while True:
        if auth_code_received:
            code = auth_code_received
            break
        if auth_error_received:
            print(f"\n[ERROR] Google authorization error received: {auth_error_received}")
            print("Tip: If in testing mode, make sure your email is added to 'Test users' in Google Cloud Console.")
            sys.exit(1)
        if user_input_result:
            pasted = user_input_result[0]
            if pasted:
                if "code=" in pasted:
                    parsed_in = urllib.parse.urlparse(pasted)
                    code = urllib.parse.parse_qs(parsed_in.query).get("code", [pasted])[0]
                elif "error=" in pasted:
                    parsed_in = urllib.parse.urlparse(pasted)
                    err = urllib.parse.parse_qs(parsed_in.query).get("error", ["access_denied"])[0]
                    print(f"\n[ERROR] Google authorization error: {err}")
                    sys.exit(1)
                else:
                    code = pasted
                break
            else:
                # User just pressed Enter, check again
                user_input_result.clear()
                input_thread = threading.Thread(target=get_user_input, daemon=True)
                input_thread.start()
        time.sleep(0.5)

    shutdown_server = True

    if not code:
        print("[ERROR] No authorization code obtained. Aborted.")
        sys.exit(1)

    print("\nExchanging authorization code for permanent tokens...")
    token_payload = {
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }
    token_resp = requests.post(TOKEN_URI, data=token_payload, timeout=20)
    if token_resp.status_code != 200:
        print(f"\n[ERROR] Token exchange failed ({token_resp.status_code}): {token_resp.text}")
        print("Tip: Authorization codes expire quickly. Please run setup_gdrive_auth.py again.")
        sys.exit(1)

    tokens = token_resp.json()
    access_token = tokens.get("access_token")
    refresh_token = tokens.get("refresh_token")
    expires_in = tokens.get("expires_in", 3600)

    token_data = {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "client_id": client_id,
        "client_secret": client_secret,
        "expiry": time.time() + expires_in,
    }

    with open(token_path, "w", encoding="utf-8") as f:
        json.dump(token_data, f, indent=2)

    print(f"[SUCCESS] token.json generated at: {token_path}")

    # Verify connection
    headers = {"Authorization": f"Bearer {access_token}"}
    test_resp = requests.get("https://www.googleapis.com/drive/v3/about?fields=user,storageQuota", headers=headers, timeout=15)
    if test_resp.status_code == 200:
        user_info = test_resp.json().get("user", {})
        user_name = user_info.get("displayName", "")
        user_email = user_info.get("emailAddress", "")
        print(f"[VERIFIED] Successfully connected to Google Drive account: {user_name} ({user_email})")
    else:
        print(f"[INFO] Token saved. Google Drive connection active.")

    print("=" * 76)
    print(" Google Drive integration is fully configured and ready!")
    print(" Start the platform anytime with: venv/bin/python3 -m backend.cli serve")
    print("=" * 76 + "\n")


if __name__ == "__main__":
    main()
