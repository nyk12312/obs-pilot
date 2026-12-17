import mimetypes
import os
import urllib.parse

from . import core
from .base import Platform
from .core import ApiError

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"


class YouTube(Platform):
    name = "youtube"
    label = "YouTube"
    console = "https://console.cloud.google.com/apis/credentials"
    api_base = "https://www.googleapis.com/youtube/v3"
    # YouTube only, no other Google data. `youtube` = manage the channel's
    # videos and broadcasts; `youtube.upload` = upload.
    scopes = ["https://www.googleapis.com/auth/youtube",
              "https://www.googleapis.com/auth/youtube.upload"]
    features = ["info", "set_info", "category", "stats", "upload", "api"]
    notes = ("Quota 10,000 units/day per Google project (title change 50, upload ~100-1,600). "
             "Uploads default to private here; public only on the owner's word.")

    def authorize_url(self, app, redirect, state, challenge):
        return AUTH + "?" + urllib.parse.urlencode({
            "client_id": app["client_id"], "redirect_uri": redirect, "response_type": "code",
            "scope": " ".join(self.scopes), "state": state, "access_type": "offline",
            "prompt": "consent", "code_challenge": challenge, "code_challenge_method": "S256"})

    def exchange(self, app, code, redirect, verifier):
        return core.expires(core.http("POST", TOKEN, form={
            "code": code, "client_id": app["client_id"], "client_secret": app["client_secret"],
            "redirect_uri": redirect, "grant_type": "authorization_code",
            "code_verifier": verifier}))

    def refresh(self, app, tok):
        return core.expires(core.http("POST", TOKEN, form={
            "client_id": app["client_id"], "client_secret": app["client_secret"],
            "grant_type": "refresh_token", "refresh_token": tok["refresh_token"]}))

    def revoke(self, app, tok):
        core.http("POST", "https://oauth2.googleapis.com/revoke",
                  form={"token": tok.get("refresh_token") or tok["access_token"]})

    def after_login(self, tok):
        r = core.http("GET", f"{self.api_base}/channels", params={"part": "snippet", "mine": "true"},
                      headers={"Authorization": f"Bearer {tok['access_token']}"})
        if not r.get("items"):
            raise ApiError("YouTube: this Google account has no channel")
        c = r["items"][0]
        return {"channel_id": c["id"], "display_name": c["snippet"]["title"]}

    def _broadcast(self):
        for status in ("active", "upcoming"):
            r = self.api("GET", "/liveBroadcasts", {"part": "id,snippet,status",
                                                    "broadcastStatus": status,
                                                    "broadcastType": "all", "maxResults": 5})
            if r.get("items"):
                return status, r["items"][0]
        return None, None

    def _categories(self):
        r = self.api("GET", "/videoCategories", {"part": "snippet", "regionCode": "US", "hl": "en"})
        return [{"id": c["id"], "name": c["snippet"]["title"]}
                for c in r["items"] if c["snippet"].get("assignable")]

    def search_category(self, query):
        q = query.lower()
        return [c for c in self._categories() if q in c["name"].lower()]

    def get_info(self):
        status, b = self._broadcast()
        if not b:
            return {"live": False, "broadcast": None,
                    "note": "no active or upcoming broadcast on this channel"}
        v = self.api("GET", "/videos", {"part": "snippet,liveStreamingDetails", "id": b["id"]})["items"][0]
        cats = {c["id"]: c["name"] for c in self._categories()}
        sn = v["snippet"]
        return {"live": status == "active", "broadcast": b["id"], "title": sn["title"],
                "description": sn.get("description", ""), "tags": sn.get("tags", []),
                "category": cats.get(sn.get("categoryId"), sn.get("categoryId")),
                "viewers": int(v.get("liveStreamingDetails", {}).get("concurrentViewers", 0) or 0),
                "url": f"https://youtu.be/{b['id']}"}

    def set_info(self, title=None, category=None, tags=None, language=None, description=None):
        status, b = self._broadcast()
        if not b:
            raise ApiError("YouTube: no active or upcoming broadcast to edit")
        sn = self.api("GET", "/videos", {"part": "snippet", "id": b["id"]})["items"][0]["snippet"]
        new = {"title": sn["title"], "description": sn.get("description", ""),
               "categoryId": sn.get("categoryId", "20"), "tags": sn.get("tags", [])}
        if sn.get("defaultLanguage"):
            new["defaultLanguage"] = sn["defaultLanguage"]
        if title is not None:
            if len(title) > 100:
                raise ApiError("YouTube: title max 100 characters")
            new["title"] = title
        if description is not None:
            new["description"] = description
        if tags is not None:
            if sum(len(t) + 1 for t in tags) > 500:
                raise ApiError("YouTube: tags max 500 characters together")
            new["tags"] = tags
        if category:
            hit = [c for c in self._categories() if c["name"].lower() == category.lower()] \
                or self.search_category(category)
            if not hit:
                raise ApiError(f"YouTube: no category '{category}'")
            new["categoryId"] = hit[0]["id"]
        if language:
            new["defaultLanguage"] = new["defaultAudioLanguage"] = language
        self.api("PUT", "/videos", {"part": "snippet"}, {"id": b["id"], "snippet": new})
        return self.get_info()

    def stats(self):
        c = self.api("GET", "/channels", {"part": "statistics", "mine": "true"})["items"][0]["statistics"]
        return {"subscribers": int(c.get("subscriberCount", 0)), "views": int(c.get("viewCount", 0)),
                "videos": int(c.get("videoCount", 0))}

    def upload(self, path, title, description="", tags=None, privacy="private"):
        if privacy not in ("private", "unlisted", "public"):
            raise ApiError("privacy: private | unlisted | public")
        size = os.path.getsize(path)
        ctype = mimetypes.guess_type(path)[0] or "video/mp4"
        tok = core.access(self)
        meta = {"snippet": {"title": title[:100], "description": description, "tags": tags or [],
                            "categoryId": "20"},
                "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
        _, hdrs, _ = core.http("POST", UPLOAD, params={"uploadType": "resumable",
                                                       "part": "snippet,status"},
                               headers={**self.headers(tok), "X-Upload-Content-Length": str(size),
                                        "X-Upload-Content-Type": ctype},
                               json_body=meta, want_headers=True)
        loc = hdrs.get("Location") or hdrs.get("location")
        with open(path, "rb") as f:
            v = core.http("PUT", loc, data=f.read(), timeout=1800,
                          headers={"Content-Type": ctype, "Content-Length": str(size)})
        return {"id": v["id"], "privacy": v["status"]["privacyStatus"],
                "url": f"https://youtu.be/{v['id']}"}
