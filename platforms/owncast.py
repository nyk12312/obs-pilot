from . import core
from .base import Platform
from .core import ApiError


class Owncast(Platform):
    """Self-hosted Owncast server. Access token from the server's admin
    (Integrations > Access Tokens)."""
    name = "owncast"
    label = "Owncast"
    console = "<your server>/admin/access-tokens"
    key_auth = True
    app_fields = ["server_url", "access_token"]
    scopes = ["HAS_ADMIN_ACCESS"]
    features = ["info", "set_info", "stats", "api"]
    notes = "Self-hosted. Token needs 'Has admin access' for the title; nothing that chats as the owner."

    def _app(self):
        a = core.app(self.name, self.app_fields)
        return a["server_url"].rstrip("/"), a["access_token"]

    def connect(self, app):
        st = core.http("GET", app["server_url"].rstrip("/") + "/api/config")
        return {"display_name": st.get("name") or app["server_url"]}

    def api(self, method, path, params=None, body=None, **kw):
        core.access(self)
        base, tok = self._app()
        url = path if path.startswith("http") else base + path
        return core.http(method, url, params=params, json_body=body,
                         headers={"Authorization": f"Bearer {tok}"}, **kw)

    def get_info(self):
        base, _ = self._app()
        try:
            s = core.http("GET", base + "/api/status")
        except ApiError:
            s = self.api("GET", "/api/integrations/status")
        c = core.http("GET", base + "/api/config")
        return {"live": bool(s.get("online")), "title": s.get("streamTitle") or c.get("streamTitle"),
                "tags": c.get("tags", []), "viewers": s.get("viewerCount", 0),
                "summary": c.get("summary"), "url": base}

    def set_info(self, title=None, category=None, tags=None, language=None, description=None):
        if title is None:
            raise ApiError("Owncast: only the stream title can be set with an access token")
        self.api("POST", "/api/integrations/streamtitle", body={"value": title})
        return self.get_info()

    def stats(self):
        base, _ = self._app()
        s = core.http("GET", base + "/api/status")
        return {"viewers": s.get("viewerCount", 0), "session_max_viewers": s.get("sessionMaxViewerCount")}
