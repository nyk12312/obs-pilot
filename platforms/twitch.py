import re
import urllib.parse

from . import core
from .base import Platform
from .core import ApiError

ID = "https://id.twitch.tv/oauth2"


class Twitch(Platform):
    name = "twitch"
    label = "Twitch"
    console = "https://dev.twitch.tv/console/apps/create"
    api_base = "https://api.twitch.tv/helix"
    uses_pkce = False
    # Stream work only. Left out on purpose: private data (email, whispers,
    # follows, own subs, block list), account-critical rights (stream key,
    # mods, editors, VIPs, bans, VOD delete, chat delete, profile edit) and
    # speaking as the owner (chat, announcements, shoutouts).
    scopes = [
        "channel:manage:broadcast", "channel:manage:schedule", "clips:edit",
        "channel:manage:polls", "channel:manage:predictions", "channel:manage:redemptions",
        "channel:manage:raids", "channel:manage:ads", "channel:read:ads",
        "channel:read:subscriptions", "moderator:read:followers", "bits:read",
        "channel:read:goals", "channel:read:hype_train", "user:read:chat",
        "moderator:read:automod_settings", "moderator:read:blocked_terms",
        "moderator:manage:blocked_terms", "moderation:read", "channel:read:vips",
        "channel:read:editors",
    ]
    features = ["info", "set_info", "category", "stats", "clip", "marker", "poll", "api"]

    def authorize_url(self, app, redirect, state, challenge):
        return f"{ID}/authorize?" + urllib.parse.urlencode({
            "client_id": app["client_id"], "redirect_uri": redirect, "response_type": "code",
            "scope": " ".join(self.scopes), "state": state, "force_verify": "true"})

    def exchange(self, app, code, redirect, verifier):
        r = core.http("POST", f"{ID}/token", form={
            "client_id": app["client_id"], "client_secret": app["client_secret"], "code": code,
            "grant_type": "authorization_code", "redirect_uri": redirect})
        return core.expires(r)

    def refresh(self, app, tok):
        r = core.http("POST", f"{ID}/token", form={
            "client_id": app["client_id"], "client_secret": app["client_secret"],
            "grant_type": "refresh_token", "refresh_token": tok["refresh_token"]})
        return core.expires(r)

    def revoke(self, app, tok):
        core.http("POST", f"{ID}/revoke", form={"client_id": app["client_id"],
                                                 "token": tok["access_token"]})

    def headers(self, tok):
        return {"Authorization": f"Bearer {tok['access_token']}",
                "Client-Id": core.app(self.name)["client_id"]}

    def after_login(self, tok):
        u = core.http("GET", f"{self.api_base}/users", headers={
            "Authorization": f"Bearer {tok['access_token']}",
            "Client-Id": core.app(self.name)["client_id"]})["data"][0]
        return {"user_id": u["id"], "login": u["login"], "display_name": u["display_name"]}

    @property
    def uid(self):
        return core.access(self)["user_id"]

    def get_info(self):
        c = self.api("GET", "/channels", {"broadcaster_id": self.uid})["data"][0]
        s = self.api("GET", "/streams", {"user_id": self.uid})["data"]
        return {"live": bool(s), "title": c["title"], "category": c["game_name"],
                "tags": c.get("tags", []), "language": c["broadcaster_language"],
                "viewers": s[0]["viewer_count"] if s else 0,
                "started_at": s[0]["started_at"] if s else None,
                "url": f"https://twitch.tv/{c['broadcaster_login']}"}

    def search_category(self, query):
        d = self.api("GET", "/search/categories", {"query": query, "first": 10})["data"]
        return [{"id": x["id"], "name": x["name"]} for x in d]

    def _category_id(self, name):
        hits = self.search_category(name)
        exact = [h for h in hits if h["name"].lower() == name.lower()]
        if not (exact or hits):
            raise ApiError(f"Twitch: no category '{name}'")
        return (exact or hits)[0]

    def set_info(self, title=None, category=None, tags=None, language=None, description=None):
        body = {}
        if title is not None:
            if len(title) > 140:
                raise ApiError("Twitch: title max 140 characters")
            body["title"] = title
        if category:
            body["game_id"] = self._category_id(category)["id"]
        if tags is not None:
            bad = [t for t in tags if len(t) > 25 or not re.fullmatch(r"\w+", t)]
            if len(tags) > 10 or bad:
                raise ApiError(f"Twitch: max 10 tags, each max 25 letters/digits, no spaces: {bad}")
            body["tags"] = tags
        if language:
            body["broadcaster_language"] = language
        if not body:
            raise ApiError("nothing to set")
        self.api("PATCH", "/channels", {"broadcaster_id": self.uid}, body)
        return self.get_info()

    def stats(self):
        out = {"followers": self.api("GET", "/channels/followers",
                                     {"broadcaster_id": self.uid, "first": 1})["total"]}
        try:
            out["subscribers"] = self.api("GET", "/subscriptions",
                                          {"broadcaster_id": self.uid, "first": 1})["total"]
        except ApiError:
            out["subscribers"] = None  # not affiliate
        return out

    def clip(self, description=""):
        d = self.api("POST", "/clips", {"broadcaster_id": self.uid})["data"][0]
        return {"id": d["id"], "edit_url": d["edit_url"], "url": f"https://clips.twitch.tv/{d['id']}"}

    def marker(self, description=""):
        d = self.api("POST", "/streams/markers", body={"user_id": self.uid,
                                                       "description": description[:140]})
        return d["data"][0]

    def poll(self, title, choices, seconds=120):
        d = self.api("POST", "/polls", body={
            "broadcaster_id": self.uid, "title": title[:60],
            "choices": [{"title": c[:25]} for c in choices[:5]],
            "duration": max(15, min(1800, int(seconds)))})
        return d["data"][0]
