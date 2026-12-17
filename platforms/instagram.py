from . import core
from .core import ApiError
from .facebook import GRAPH, Facebook


class Instagram(Facebook):
    """Instagram professional account linked to a Facebook Page, via the
    Graph API (Facebook Login). Read only for LIVE."""
    name = "instagram"
    label = "Instagram"
    console = "https://developers.facebook.com/apps (same app as Facebook works)"
    scopes = ["instagram_basic", "pages_show_list", "pages_read_engagement"]
    features = ["info", "stats", "api"]
    notes = ("Needs a Creator/Business account linked to a Facebook Page. LIVE is read only "
             "(is live, comments); Instagram has no API to set a live title.")

    def after_login(self, tok):
        base = super().after_login(tok)
        r = core.http("GET", f"{GRAPH}/{base['page_id']}", params={
            "fields": "instagram_business_account{id,username}",
            "access_token": base["page_token"]})
        ig = r.get("instagram_business_account")
        if not ig:
            raise ApiError("Instagram: the Page has no linked Instagram professional account")
        return {**base, "ig_id": ig["id"], "display_name": ig.get("username")}

    def get_info(self):
        ig = core.access(self)["ig_id"]
        d = self.api("GET", f"/{ig}/live_media", {"fields": "id,media_type,media_product_type,timestamp"})
        live = d.get("data", [])
        return {"live": bool(live), "live_media": live[0]["id"] if live else None,
                "title": None, "note": "Instagram has no live title API"}

    def set_info(self, *a, **k):
        raise ApiError("Instagram: no API to set live title or category")

    def stats(self):
        ig = core.access(self)["ig_id"]
        p = self.api("GET", f"/{ig}", {"fields": "username,followers_count,follows_count,media_count"})
        return {"followers": p.get("followers_count"), "following": p.get("follows_count"),
                "posts": p.get("media_count")}
