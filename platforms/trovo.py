import urllib.parse

from . import core
from .base import Platform
from .core import ApiError

API = "https://open-api.trovo.live/openplatform"


class Trovo(Platform):
    name = "trovo"
    label = "Trovo"
    console = "https://developer.trovo.live"
    api_base = API
    uses_pkce = False
    # Profile + channel read/update. Left out: chat send, moderation, subs list.
    scopes = ["user_details_self", "channel_details_self", "channel_update_self"]
    features = ["info", "set_info", "category", "stats", "api"]
    notes = "Trovo's docs were unreachable while building; endpoints follow the known API, verify on first login."

    def _h(self, extra=None):
        return {"Accept": "application/json", "Client-ID": core.app(self.name)["client_id"],
                **(extra or {})}

    def authorize_url(self, app, redirect, state, challenge):
        return "https://open.trovo.live/page/login.html?" + urllib.parse.urlencode({
            "client_id": app["client_id"], "response_type": "code",
            "scope": "+".join(self.scopes), "redirect_uri": redirect, "state": state},
            safe="+")

    def exchange(self, app, code, redirect, verifier):
        return core.expires(core.http("POST", f"{API}/exchangetoken", headers=self._h(), json_body={
            "client_secret": app["client_secret"], "grant_type": "authorization_code",
            "code": code, "redirect_uri": redirect}))

    def refresh(self, app, tok):
        return core.expires(core.http("POST", f"{API}/refreshtoken", headers=self._h(), json_body={
            "client_secret": app["client_secret"], "grant_type": "refresh_token",
            "refresh_token": tok["refresh_token"]}))

    def revoke(self, app, tok):
        core.http("POST", f"{API}/revoke", headers=self._h(),
                  json_body={"access_token": tok["access_token"]})

    def headers(self, tok):
        return self._h({"Authorization": f"OAuth {tok['access_token']}"})

    def after_login(self, tok):
        u = core.http("GET", f"{API}/getuserinfo",
                      headers=self._h({"Authorization": f"OAuth {tok['access_token']}"}))
        return {"user_id": u["userId"], "channel_id": u["channelId"],
                "display_name": u.get("nickName") or u.get("userName")}

    @property
    def cid(self):
        return core.access(self)["channel_id"]

    def _channel(self):
        return self.api("POST", "/channels/id", body={"channel_id": self.cid})

    def get_info(self):
        c = self._channel()
        return {"live": bool(c.get("is_live")), "title": c.get("live_title"),
                "category": c.get("category_name"), "language": c.get("language_code"),
                "viewers": c.get("current_viewers", 0), "url": c.get("channel_url")}

    def search_category(self, query):
        d = self.api("POST", "/searchcategory", body={"query": query, "limit": 10})
        return [{"id": x["id"], "name": x["name"]} for x in d.get("category_info", [])]

    def set_info(self, title=None, category=None, tags=None, language=None, description=None):
        body = {"channel_id": self.cid}
        if title is not None:
            body["live_title"] = title
        if category:
            hits = self.search_category(category)
            exact = [h for h in hits if h["name"].lower() == category.lower()]
            if not (exact or hits):
                raise ApiError(f"Trovo: no category '{category}'")
            body["category_id"] = (exact or hits)[0]["id"]
        if language:
            body["language_code"] = language
        if len(body) == 1:
            raise ApiError("Trovo: title, category or language")
        self.api("POST", "/channels/update", body=body)
        return self.get_info()

    def stats(self):
        c = self._channel()
        return {"followers": c.get("followers"), "subscribers": c.get("subscriber_num")}
