import base64
import urllib.parse

from . import core
from .base import Platform
from .core import ApiError

API = "https://api.restream.io"


class Restream(Platform):
    """Multistreaming hub: one login, titles on every connected channel."""
    name = "restream"
    label = "Restream"
    console = "https://developers.restream.io/apps"
    api_base = f"{API}/v2"
    uses_pkce = False
    # Profile, channels (list, on/off, title), events, chat read. Left out:
    # stream key.
    scopes = ["profile.read", "channels.read", "channels.write", "chat.read"]
    features = ["info", "set_info", "api"]
    notes = ("set_info writes title/description per enabled channel via /user/channel-meta, "
             "which Restream's current docs no longer list; verify on first use.")

    def _basic(self, app):
        raw = f"{app['client_id']}:{app['client_secret']}".encode()
        return {"Authorization": "Basic " + base64.b64encode(raw).decode()}

    def authorize_url(self, app, redirect, state, challenge):
        return f"{API}/login?" + urllib.parse.urlencode({
            "response_type": "code", "client_id": app["client_id"], "redirect_uri": redirect,
            "state": state, "scope": " ".join(self.scopes)})

    def exchange(self, app, code, redirect, verifier):
        return core.expires(core.http("POST", f"{API}/oauth/token", headers=self._basic(app), form={
            "grant_type": "authorization_code", "redirect_uri": redirect, "code": code}))

    def refresh(self, app, tok):
        return core.expires(core.http("POST", f"{API}/oauth/token", headers=self._basic(app), form={
            "grant_type": "refresh_token", "refresh_token": tok["refresh_token"]}))

    def revoke(self, app, tok):
        core.http("POST", f"{API}/oauth/revoke", headers=self._basic(app),
                  form={"token": tok.get("refresh_token") or tok["access_token"]})

    def after_login(self, tok):
        u = core.http("GET", f"{self.api_base}/user/profile",
                      headers={"Authorization": f"Bearer {tok['access_token']}"})
        return {"user_id": u.get("id"), "display_name": u.get("username")}

    def _channels(self):
        return self.api("GET", "/user/channels")

    def get_info(self):
        chans = self._channels()
        live = self.api("GET", "/user/events/in-progress") or []
        out = []
        for c in chans:
            meta = {}
            if c.get("enabled"):
                try:
                    meta = self.api("GET", f"/user/channel-meta/{c['id']}") or {}
                except ApiError:
                    pass
            out.append({"id": c["id"], "platform": c.get("platformId") or c.get("streamingPlatformId"),
                        "name": c.get("displayName"), "enabled": c.get("enabled"),
                        "title": meta.get("title"), "url": c.get("channelUrl")})
        return {"live": bool(live), "channels": out}

    def set_info(self, title=None, category=None, tags=None, language=None, description=None):
        if title is None and description is None:
            raise ApiError("Restream: only title and description")
        done = []
        for c in self._channels():
            if not c.get("enabled"):
                continue
            body = {k: v for k, v in (("title", title), ("description", description)) if v is not None}
            try:
                self.api("PATCH", f"/user/channel-meta/{c['id']}", body=body)
                done.append(c.get("displayName"))
            except ApiError as e:
                done.append(f"{c.get('displayName')}: {e}")
        return {"updated": done}
