import os
import urllib.parse

from . import core
from .base import Platform
from .core import ApiError

VER = os.environ.get("OBS_PILOT_FB_VERSION", "v26.0")
GRAPH = f"https://graph.facebook.com/{VER}"


class Facebook(Platform):
    name = "facebook"
    label = "Facebook"
    console = "https://developers.facebook.com/apps"
    api_base = GRAPH
    uses_pkce = False
    # Live videos on the owner's Page (title/description), Page followers.
    scopes = ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "publish_video"]
    features = ["info", "set_info", "stats", "api"]
    notes = ("Works on a Facebook Page (not a personal profile). Without App Review only "
             "app admins/testers can log in, which is enough for the owner. No category/tags API. "
             "Set OBS_PILOT_FB_PAGE to pick a page if the account has several.")

    def authorize_url(self, app, redirect, state, challenge):
        return f"https://www.facebook.com/{VER}/dialog/oauth?" + urllib.parse.urlencode({
            "client_id": app["client_id"], "redirect_uri": redirect, "state": state,
            "scope": ",".join(self.scopes), "response_type": "code"})

    def exchange(self, app, code, redirect, verifier):
        short = core.http("GET", f"{GRAPH}/oauth/access_token", params={
            "client_id": app["client_id"], "client_secret": app["client_secret"],
            "redirect_uri": redirect, "code": code})
        long = core.http("GET", f"{GRAPH}/oauth/access_token", params={
            "grant_type": "fb_exchange_token", "client_id": app["client_id"],
            "client_secret": app["client_secret"], "fb_exchange_token": short["access_token"]})
        out = core.expires(long)
        out.pop("expires_at", None)  # only the non-expiring page token is used
        return out

    def revoke(self, app, tok):
        core.http("DELETE", f"{GRAPH}/me/permissions", params={"access_token": tok["access_token"]})

    def after_login(self, tok):
        pages = core.http("GET", f"{GRAPH}/me/accounts", params={
            "access_token": tok["access_token"], "fields": "id,name,access_token"})["data"]
        if not pages:
            raise ApiError("Facebook: no Page on this account; live API needs a Page")
        want = os.environ.get("OBS_PILOT_FB_PAGE", "").lower()
        p = next((x for x in pages if want and want in (x["id"], x["name"].lower())), pages[0])
        # A page token from a long-lived user token does not expire.
        return {"page_id": p["id"], "display_name": p["name"], "page_token": p["access_token"]}

    def api(self, method, path, params=None, body=None, **kw):
        tok = core.access(self)
        url = path if path.startswith("http") else GRAPH + path
        params = {**(params or {}), "access_token": tok["page_token"]}
        return core.http(method, url, params=params, form=body, **kw)

    def headers(self, tok):
        return {}

    def _live(self):
        pid = core.access(self)["page_id"]
        d = self.api("GET", f"/{pid}/live_videos", {
            "fields": "id,title,description,status,live_views,permalink_url", "limit": 25})["data"]
        for want in ("LIVE", "SCHEDULED_UNPUBLISHED", "SCHEDULED_LIVE", "UNPUBLISHED"):
            hit = [v for v in d if v.get("status") == want]
            if hit:
                return hit[0]
        return None

    def get_info(self):
        v = self._live()
        if not v:
            return {"live": False, "note": "no live or scheduled live video on the Page"}
        return {"live": v["status"] == "LIVE", "id": v["id"], "title": v.get("title"),
                "description": v.get("description"), "viewers": v.get("live_views", 0),
                "url": "https://facebook.com" + v["permalink_url"] if v.get("permalink_url", "").startswith("/")
                else v.get("permalink_url")}

    def set_info(self, title=None, category=None, tags=None, language=None, description=None):
        v = self._live()
        if not v:
            raise ApiError("Facebook: no live or scheduled live video to edit")
        body = {k: x for k, x in (("title", title), ("description", description)) if x is not None}
        if not body:
            raise ApiError("Facebook: only title and description can be set")
        self.api("POST", f"/{v['id']}", body=body)
        return self.get_info()

    def stats(self):
        pid = core.access(self)["page_id"]
        p = self.api("GET", f"/{pid}", {"fields": "followers_count,fan_count"})
        return {"followers": p.get("followers_count"), "likes": p.get("fan_count")}
