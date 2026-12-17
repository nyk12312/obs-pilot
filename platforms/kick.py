import urllib.parse

from . import core
from .base import Platform
from .core import ApiError

ID = "https://id.kick.com/oauth"


class Kick(Platform):
    name = "kick"
    label = "Kick"
    console = "https://kick.com/settings/developer"
    api_base = "https://api.kick.com/public/v1"
    # Read profile + channel, change title/category/tags. Left out: chat
    # (speaking as owner), stream key, moderation (bans).
    scopes = ["user:read", "channel:read", "channel:write", "events:subscribe"]
    features = ["info", "set_info", "category", "stats", "api"]
    notes = "Kick's public API has no follower count; subscriber counts only. Max 10 custom tags."

    def authorize_url(self, app, redirect, state, challenge):
        return f"{ID}/authorize?" + urllib.parse.urlencode({
            "response_type": "code", "client_id": app["client_id"], "redirect_uri": redirect,
            "scope": " ".join(self.scopes), "state": state, "code_challenge": challenge,
            "code_challenge_method": "S256"})

    def exchange(self, app, code, redirect, verifier):
        return core.expires(core.http("POST", f"{ID}/token", form={
            "grant_type": "authorization_code", "client_id": app["client_id"],
            "client_secret": app["client_secret"], "redirect_uri": redirect,
            "code_verifier": verifier, "code": code}))

    def refresh(self, app, tok):
        return core.expires(core.http("POST", f"{ID}/token", form={
            "grant_type": "refresh_token", "client_id": app["client_id"],
            "client_secret": app["client_secret"], "refresh_token": tok["refresh_token"]}))

    def revoke(self, app, tok):
        core.http("POST", f"{ID}/revoke", params={"token": tok["access_token"],
                                                   "token_hint_type": "access_token"})

    def after_login(self, tok):
        u = core.http("GET", f"{self.api_base}/users",
                      headers={"Authorization": f"Bearer {tok['access_token']}"})["data"][0]
        return {"user_id": u["user_id"], "display_name": u.get("name")}

    def _channel(self):
        return self.api("GET", "/channels")["data"][0]

    def get_info(self):
        c = self._channel()
        s = c.get("stream") or {}
        return {"live": bool(s.get("is_live")), "title": c.get("stream_title"),
                "category": (c.get("category") or {}).get("name"),
                "tags": s.get("custom_tags") or c.get("custom_tags") or [],
                "language": s.get("language"), "viewers": s.get("viewer_count", 0),
                "url": f"https://kick.com/{c.get('slug')}"}

    def search_category(self, query):
        try:
            d = self.api("GET", "/categories", {"q": query})["data"]  # v1, deprecated
        except ApiError:
            d = self.api("GET", "https://api.kick.com/public/v2/categories", {"name": query})["data"]
        return [{"id": x["id"], "name": x["name"]} for x in d]

    def set_info(self, title=None, category=None, tags=None, language=None, description=None):
        body = {}
        if title is not None:
            body["stream_title"] = title
        if category:
            hits = self.search_category(category)
            exact = [h for h in hits if h["name"].lower() == category.lower()]
            if not (exact or hits):
                raise ApiError(f"Kick: no category '{category}'")
            body["category_id"] = (exact or hits)[0]["id"]
        if tags is not None:
            if len(tags) > 10:
                raise ApiError("Kick: max 10 tags")
            body["custom_tags"] = tags
        if not body:
            raise ApiError("nothing to set")
        self.api("PATCH", "/channels", body=body)
        return self.get_info()

    def stats(self):
        c = self._channel()
        return {"subscribers": c.get("active_subscribers_count"),
                "gifted_subscribers": c.get("active_gifted_subscribers_count")}
