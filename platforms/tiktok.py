import os
import time
import urllib.parse

from . import core
from .base import Platform
from .core import ApiError

API = "https://open.tiktokapis.com/v2"
MB = 1024 * 1024


class TikTok(Platform):
    name = "tiktok"
    label = "TikTok"
    console = "https://developers.tiktok.com/apps"
    api_base = API
    hex_pkce = True  # TikTok desktop login: hex SHA-256 code_challenge
    # Profile + stats, list own videos, upload to the owner's inbox as a
    # draft. Left out: video.publish (direct public posting).
    scopes = ["user.info.basic", "user.info.profile", "user.info.stats", "video.list",
              "video.upload"]
    features = ["stats", "upload", "api"]
    notes = ("TikTok has no public API for LIVE (title, key, viewers). Uploads land as a draft "
             "in the TikTok app inbox; the owner adds sound/text and posts. Max 5 unposted drafts per 24 h, "
             "6 upload requests per minute.")

    def authorize_url(self, app, redirect, state, challenge):
        return "https://www.tiktok.com/v2/auth/authorize/?" + urllib.parse.urlencode({
            "client_key": app["client_id"], "scope": ",".join(self.scopes),
            "response_type": "code", "redirect_uri": redirect, "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256"})

    def _token(self, form):
        r = core.http("POST", f"{API}/oauth/token/", form=form)
        if "access_token" not in r:
            raise ApiError(f"TikTok token: {r.get('error_description') or r}")
        out = core.expires(r)
        if r.get("refresh_expires_in"):
            out["refresh_expires_at"] = int(time.time()) + int(r["refresh_expires_in"])
        return out

    def exchange(self, app, code, redirect, verifier):
        return self._token({"client_key": app["client_id"], "client_secret": app["client_secret"],
                            "code": code, "grant_type": "authorization_code",
                            "redirect_uri": redirect, "code_verifier": verifier})

    def refresh(self, app, tok):
        return self._token({"client_key": app["client_id"], "client_secret": app["client_secret"],
                            "grant_type": "refresh_token", "refresh_token": tok["refresh_token"]})

    def revoke(self, app, tok):
        core.http("POST", f"{API}/oauth/revoke/", form={
            "client_key": app["client_id"], "client_secret": app["client_secret"],
            "token": tok["access_token"]})

    def _user(self, access_token=None, fields="open_id,display_name,username"):
        h = {"Authorization": f"Bearer {access_token}"} if access_token else None
        r = (core.http("GET", f"{API}/user/info/", params={"fields": fields}, headers=h)
             if h else self.api("GET", "/user/info/", {"fields": fields}))
        err = r.get("error", {})
        if err.get("code") not in (None, "ok"):
            raise ApiError(f"TikTok: {err}")
        return r["data"]["user"]

    def after_login(self, tok):
        u = self._user(tok["access_token"])
        return {"display_name": u.get("display_name"), "login": u.get("username")}

    def stats(self):
        u = self._user(fields="follower_count,following_count,likes_count,video_count")
        return {"followers": u.get("follower_count"), "following": u.get("following_count"),
                "likes": u.get("likes_count"), "videos": u.get("video_count")}

    def upload(self, path, title, description="", tags=None, privacy="private"):
        size = os.path.getsize(path)
        if size <= 64 * MB:
            chunk, count = size, 1
        else:
            chunk = 10 * MB
            count = size // chunk  # remainder rides on the last chunk
        r = self.api("POST", "/post/publish/inbox/video/init/", body={
            "source_info": {"source": "FILE_UPLOAD", "video_size": size,
                            "chunk_size": chunk, "total_chunk_count": count}})
        if r.get("error", {}).get("code") not in (None, "ok"):
            raise ApiError(f"TikTok: {r['error']}")
        pid, url = r["data"]["publish_id"], r["data"]["upload_url"]
        with open(path, "rb") as f:
            for i in range(count):
                start = i * chunk
                end = size - 1 if i == count - 1 else start + chunk - 1
                f.seek(start)
                part = f.read(end - start + 1)
                core.http("PUT", url, data=part, timeout=600, headers={
                    "Content-Type": "video/mp4", "Content-Length": str(len(part)),
                    "Content-Range": f"bytes {start}-{end}/{size}"})
        status = None
        for _ in range(30):
            s = self.api("POST", "/post/publish/status/fetch/", body={"publish_id": pid})
            status = s.get("data", {}).get("status")
            if status in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE", "FAILED"):
                break
            time.sleep(2)
        return {"publish_id": pid, "status": status,
                "next": "open TikTok app > inbox notification > edit and post"}
