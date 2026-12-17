"""Common interface every platform implements. Methods a platform's API does
not offer raise NotSupported with the reason."""
from . import core
from .core import NotSupported


class Platform:
    name = ""
    label = ""
    console = ""          # where the owner registers the app
    scopes: list[str] = []
    uses_pkce = True
    hex_pkce = False
    api_base = ""
    features: list[str] = []
    notes = ""
    app_fields = ["client_id", "client_secret"]  # what the owner puts in apps.json
    key_auth = False      # True: no OAuth, connect() checks the values from apps.json

    def connect(self, app: dict) -> dict:
        raise NotImplementedError

    # --- oauth ---
    def authorize_url(self, app: dict, redirect: str, state: str, challenge: str | None) -> str:
        raise NotImplementedError

    def exchange(self, app: dict, code: str, redirect: str, verifier: str | None) -> dict:
        raise NotImplementedError

    def refresh(self, app: dict, tok: dict) -> dict:
        raise NotSupported(f"{self.label}: no refresh, log in again")

    def revoke(self, app: dict, tok: dict):
        pass

    def after_login(self, tok: dict) -> dict:
        return {}

    # --- api ---
    def headers(self, tok: dict) -> dict:
        return {"Authorization": f"Bearer {tok['access_token']}"}

    def api(self, method: str, path: str, params: dict | None = None, body=None, **kw):
        tok = core.access(self)
        url = path if path.startswith("http") else self.api_base + path
        return core.http(method, url, params=params, json_body=body,
                         headers={**self.headers(tok), **kw.pop("headers", {})}, **kw)

    def me(self) -> dict:
        return core.access(self)

    # --- features ---
    def get_info(self) -> dict:
        raise NotSupported(f"{self.label}: no stream info API")

    def set_info(self, title=None, category=None, tags=None, language=None, description=None) -> dict:
        raise NotSupported(f"{self.label}: stream info cannot be set via API")

    def search_category(self, query: str) -> list:
        raise NotSupported(f"{self.label}: no category search")

    def stats(self) -> dict:
        raise NotSupported(f"{self.label}: no stats API")

    def upload(self, path: str, title: str, description: str = "", tags=None,
               privacy: str = "private") -> dict:
        raise NotSupported(f"{self.label}: no upload API")

    def clip(self, description: str = "") -> dict:
        raise NotSupported(f"{self.label}: no clip API")

    def marker(self, description: str = "") -> dict:
        raise NotSupported(f"{self.label}: no marker API")

    def poll(self, title: str, choices: list[str], seconds: int = 120) -> dict:
        raise NotSupported(f"{self.label}: no poll API")
