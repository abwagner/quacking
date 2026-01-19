"""
Anthropic OAuth Authentication for Feud.

Provides browser-based OAuth login for Anthropic API access,
supporting both Claude Pro/Max subscribers and API key creation.
"""

import base64
import hashlib
import json
import os
import secrets
import time
import webbrowser
from dataclasses import dataclass
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode, urlparse, parse_qs

import aiohttp


# OAuth Configuration
OAUTH_CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
OAUTH_SCOPES = "org:create_api_key user:profile user:inference"
OAUTH_REDIRECT_URI = "http://localhost:9876/callback"  # Local callback
OAUTH_TOKEN_ENDPOINT = "https://console.anthropic.com/v1/oauth/token"

# Authorization endpoints
CLAUDE_AI_AUTH_URL = "https://claude.ai/oauth/authorize"
CONSOLE_AUTH_URL = "https://console.anthropic.com/oauth/authorize"


@dataclass
class OAuthCredentials:
    """OAuth credentials for Anthropic API."""
    access_token: str
    refresh_token: str
    expires_at: float  # Unix timestamp
    token_type: str = "Bearer"

    def is_expired(self, buffer_seconds: int = 60) -> bool:
        """Check if token is expired or will expire soon."""
        return time.time() >= (self.expires_at - buffer_seconds)

    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at,
            "token_type": self.token_type,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "OAuthCredentials":
        """Create from dictionary."""
        return cls(
            access_token=data["access_token"],
            refresh_token=data["refresh_token"],
            expires_at=data["expires_at"],
            token_type=data.get("token_type", "Bearer"),
        )


class PKCEChallenge:
    """PKCE (Proof Key for Code Exchange) challenge generator."""

    def __init__(self):
        # Generate random verifier (43-128 characters)
        self.verifier = secrets.token_urlsafe(32)
        # Create SHA256 hash and base64url encode
        digest = hashlib.sha256(self.verifier.encode()).digest()
        self.challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        self.method = "S256"


class OAuthCallbackHandler(BaseHTTPRequestHandler):
    """HTTP handler to receive OAuth callback."""

    def log_message(self, format, *args):
        """Suppress logging."""
        pass

    def do_GET(self):
        """Handle GET request with OAuth callback."""
        parsed = urlparse(self.path)

        if parsed.path == "/callback":
            params = parse_qs(parsed.query)

            if "code" in params:
                self.server.auth_code = params["code"][0]
                self.server.auth_error = None
                self._send_success_response()
            elif "error" in params:
                self.server.auth_code = None
                self.server.auth_error = params.get("error_description", params["error"])[0]
                self._send_error_response(self.server.auth_error)
            else:
                self.server.auth_code = None
                self.server.auth_error = "No authorization code received"
                self._send_error_response(self.server.auth_error)
        else:
            self.send_error(404)

    def _send_success_response(self):
        """Send success HTML response."""
        html = """
        <!DOCTYPE html>
        <html>
        <head><title>Feud - Authentication Successful</title></head>
        <body style="font-family: system-ui; text-align: center; padding: 50px;">
            <h1>✓ Authentication Successful</h1>
            <p>You can close this window and return to Feud.</p>
            <script>window.close();</script>
        </body>
        </html>
        """
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(html.encode())

    def _send_error_response(self, error: str):
        """Send error HTML response."""
        html = f"""
        <!DOCTYPE html>
        <html>
        <head><title>Feud - Authentication Failed</title></head>
        <body style="font-family: system-ui; text-align: center; padding: 50px;">
            <h1>✗ Authentication Failed</h1>
            <p>{error}</p>
            <p>Please close this window and try again.</p>
        </body>
        </html>
        """
        self.send_response(400)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(html.encode())


class AnthropicAuth:
    """
    Anthropic OAuth authentication manager.

    Handles browser-based OAuth login, token storage, and automatic refresh.
    """

    def __init__(self, credentials_path: Optional[Path] = None):
        """
        Initialize the auth manager.

        Args:
            credentials_path: Path to store credentials. Defaults to ~/.feud/credentials.json
        """
        if credentials_path is None:
            credentials_path = Path.home() / ".feud" / "credentials.json"
        self.credentials_path = credentials_path
        self._credentials: Optional[OAuthCredentials] = None

    @property
    def credentials(self) -> Optional[OAuthCredentials]:
        """Get current credentials, loading from disk if needed."""
        if self._credentials is None:
            self._credentials = self._load_credentials()
        return self._credentials

    def is_authenticated(self) -> bool:
        """Check if valid credentials exist."""
        creds = self.credentials
        return creds is not None and not creds.is_expired()

    def get_access_token(self) -> Optional[str]:
        """Get current access token, refreshing if needed."""
        creds = self.credentials
        if creds is None:
            return None

        if creds.is_expired():
            # Try to refresh
            import asyncio
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    # Can't refresh synchronously in async context
                    return None
                asyncio.run(self.refresh_token())
                creds = self.credentials
            except Exception:
                return None

        return creds.access_token if creds else None

    def login(self, mode: str = "claude") -> bool:
        """
        Perform OAuth login via browser.

        Args:
            mode: "claude" for Claude Pro/Max, "console" for API key creation

        Returns:
            True if login successful
        """
        import asyncio

        try:
            return asyncio.run(self._login_async(mode))
        except Exception as e:
            print(f"Login failed: {e}")
            return False

    async def _login_async(self, mode: str = "claude") -> bool:
        """Async implementation of login."""
        # Generate PKCE challenge
        pkce = PKCEChallenge()

        # Build authorization URL
        auth_url = CLAUDE_AI_AUTH_URL if mode == "claude" else CONSOLE_AUTH_URL
        params = {
            "client_id": OAUTH_CLIENT_ID,
            "redirect_uri": OAUTH_REDIRECT_URI,
            "response_type": "code",
            "scope": OAUTH_SCOPES,
            "code_challenge": pkce.challenge,
            "code_challenge_method": pkce.method,
        }
        full_url = f"{auth_url}?{urlencode(params)}"

        # Start local server to receive callback
        server = HTTPServer(("localhost", 9876), OAuthCallbackHandler)
        server.auth_code = None
        server.auth_error = None
        server.timeout = 120  # 2 minute timeout

        # Open browser
        print(f"Opening browser for authentication...")
        webbrowser.open(full_url)

        # Wait for callback
        print("Waiting for authentication (timeout: 2 minutes)...")
        start_time = time.time()
        while server.auth_code is None and server.auth_error is None:
            if time.time() - start_time > 120:
                server.server_close()
                print("Authentication timed out")
                return False
            server.handle_request()

        server.server_close()

        if server.auth_error:
            print(f"Authentication error: {server.auth_error}")
            return False

        if not server.auth_code:
            print("No authorization code received")
            return False

        # Exchange code for tokens
        return await self._exchange_code(server.auth_code, pkce.verifier)

    async def _exchange_code(self, code: str, verifier: str) -> bool:
        """Exchange authorization code for tokens."""
        async with aiohttp.ClientSession() as session:
            data = {
                "grant_type": "authorization_code",
                "client_id": OAUTH_CLIENT_ID,
                "code": code,
                "redirect_uri": OAUTH_REDIRECT_URI,
                "code_verifier": verifier,
            }

            async with session.post(OAUTH_TOKEN_ENDPOINT, data=data) as response:
                if response.status != 200:
                    error = await response.text()
                    print(f"Token exchange failed: {error}")
                    return False

                token_data = await response.json()
                self._credentials = OAuthCredentials(
                    access_token=token_data["access_token"],
                    refresh_token=token_data["refresh_token"],
                    expires_at=time.time() + token_data.get("expires_in", 3600),
                    token_type=token_data.get("token_type", "Bearer"),
                )
                self._save_credentials()
                print("Authentication successful!")
                return True

    async def refresh_token(self) -> bool:
        """Refresh the access token using the refresh token."""
        if self._credentials is None or not self._credentials.refresh_token:
            return False

        async with aiohttp.ClientSession() as session:
            data = {
                "grant_type": "refresh_token",
                "client_id": OAUTH_CLIENT_ID,
                "refresh_token": self._credentials.refresh_token,
            }

            async with session.post(OAUTH_TOKEN_ENDPOINT, data=data) as response:
                if response.status != 200:
                    return False

                token_data = await response.json()
                self._credentials = OAuthCredentials(
                    access_token=token_data["access_token"],
                    refresh_token=token_data.get("refresh_token", self._credentials.refresh_token),
                    expires_at=time.time() + token_data.get("expires_in", 3600),
                    token_type=token_data.get("token_type", "Bearer"),
                )
                self._save_credentials()
                return True

    def logout(self) -> None:
        """Clear stored credentials."""
        self._credentials = None
        if self.credentials_path.exists():
            self.credentials_path.unlink()

    def _load_credentials(self) -> Optional[OAuthCredentials]:
        """Load credentials from disk."""
        if not self.credentials_path.exists():
            return None

        try:
            data = json.loads(self.credentials_path.read_text())
            return OAuthCredentials.from_dict(data)
        except Exception:
            return None

    def _save_credentials(self) -> None:
        """Save credentials to disk."""
        if self._credentials is None:
            return

        self.credentials_path.parent.mkdir(parents=True, exist_ok=True)

        # Set restrictive permissions on credentials file
        self.credentials_path.write_text(json.dumps(self._credentials.to_dict(), indent=2))
        try:
            os.chmod(self.credentials_path, 0o600)
        except Exception:
            pass  # Windows doesn't support chmod


def get_api_credentials() -> tuple[Optional[str], str]:
    """
    Get API credentials, preferring OAuth over environment variable.

    Returns:
        Tuple of (access_token_or_api_key, auth_type)
        auth_type is "oauth" or "api_key"
    """
    # Try OAuth first
    auth = AnthropicAuth()
    if auth.is_authenticated():
        token = auth.get_access_token()
        if token:
            return token, "oauth"

    # Fall back to environment variable
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if api_key:
        return api_key, "api_key"

    return None, "none"
