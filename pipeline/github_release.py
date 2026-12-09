"""Host Reel previews (MP4 + cover) as assets of a single 'reels' release in the public repo.

Salesforce stores only the URLs (its file storage is 20 MB). Old assets are pruned.
"""

from __future__ import annotations

import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Callable, Dict, Optional

API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"
TAG = "reels"


class ReleaseStore:
    def __init__(self, repo: str, token: str, opener: Callable = urllib.request.urlopen):
        if not repo or not token:
            raise ValueError("GITHUB_REPOSITORY and GITHUB_TOKEN are required")
        self.repo = repo
        self._token = token
        self._opener = opener

    @classmethod
    def from_env(cls) -> Optional["ReleaseStore"]:
        repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")
        return cls(repo, token) if repo and token else None

    _backoff = 10.0

    def _req(self, method: str, url: str, data: Optional[bytes] = None, ctype: str = "application/json") -> Optional[dict]:
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self._token}")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "anime-facts-automation/0.1")
        if data is not None:
            req.add_header("Content-Type", ctype)
        for attempt in range(4):  # GitHub has short 5xx outages: retry instead of failing a finished Reel
            try:
                with self._opener(req, timeout=300) as resp:
                    raw = resp.read()
                    return json.loads(raw.decode()) if raw else None
            except urllib.error.HTTPError as exc:
                if exc.code < 500 or attempt == 3:
                    raise
            except urllib.error.URLError:
                if attempt == 3:
                    raise
            time.sleep(self._backoff * (attempt + 1))
        return None

    def release(self) -> dict:
        try:
            return self._req("GET", f"{API}/repos/{self.repo}/releases/tags/{TAG}")
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
        body = {"tag_name": TAG, "name": "Reel previews", "prerelease": True, "make_latest": "false",
                "body": "Auto-generated Reel previews for the InstaAgent admin site. Not a software release."}
        return self._req("POST", f"{API}/repos/{self.repo}/releases", json.dumps(body).encode())

    def upload(self, files: Dict[str, Path]) -> Dict[str, str]:
        """Upload {asset_name: path}; replaces same-named assets. Returns {asset_name: download_url}."""
        rel = self.release()
        existing = {a["name"]: a["id"] for a in rel.get("assets", [])}
        urls = {}
        for name, path in files.items():
            if name in existing:
                self._req("DELETE", f"{API}/repos/{self.repo}/releases/assets/{existing[name]}")
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
            try:
                asset = self._req("POST", f"{UPLOADS}/repos/{self.repo}/releases/{rel['id']}/assets?name={urllib.parse.quote(name)}",
                                  Path(path).read_bytes(), ctype)
            except urllib.error.HTTPError as exc:
                if exc.code != 422:
                    raise
                # a retried upload whose first attempt already landed: use the asset that exists;
                # a half-created (hidden) asset blocks the name: upload under a fresh name instead
                asset = next((a for a in self.release().get("assets", []) if a["name"] == name), None)
                if asset is None:
                    stem, dot, ext = name.rpartition(".")
                    fresh = f"{stem}-{int(time.time())}{dot}{ext}" if dot else f"{name}-{int(time.time())}"
                    asset = self._req("POST", f"{UPLOADS}/repos/{self.repo}/releases/{rel['id']}/assets?name="
                                      f"{urllib.parse.quote(fresh)}", Path(path).read_bytes(), ctype)
            urls[name] = asset["browser_download_url"]
        return urls

    def download(self, name: str, dest: Path) -> Path:
        rel = self.release()
        asset = next((a for a in rel.get("assets", []) if a["name"] == name), None)
        if not asset:
            raise FileNotFoundError(f"release asset {name} not found")
        req = urllib.request.Request(asset["url"], headers={"Authorization": f"Bearer {self._token}",
                                                            "Accept": "application/octet-stream",
                                                            "User-Agent": "anime-facts-automation/0.1"})
        with self._opener(req, timeout=300) as resp:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(resp.read())
        return dest

    # GitHub allows at most 1,000 assets in one release (docs.github.com, "About releases"; total size is unlimited).
    # At ~22 files a day, and 60 on a day the bank builds hard, age alone (45 days) would pass 1,000 within weeks and
    # every later upload would fail. So the newest MAX_ASSETS stay whatever the age: about two weeks on the busiest days,
    # far more than the bank (48 h) or the HQ page needs. 10 Dec 2026.
    MAX_ASSETS = 600

    def assets(self, release_id: int) -> List[dict]:
        """Every asset of the release, page by page (the release object itself may not list them all)."""
        out: List[dict] = []
        for page in range(1, 20):
            batch = self._req("GET", f"{API}/repos/{self.repo}/releases/{release_id}/assets?per_page=100&page={page}") or []
            out += batch
            if len(batch) < 100:
                break
        return out

    def prune(self, keep_days: int = 45, max_assets: int = MAX_ASSETS) -> int:
        rel = self.release()
        cutoff = datetime.now(timezone.utc) - timedelta(days=keep_days)
        found = sorted(self.assets(rel["id"]), key=lambda a: a["created_at"], reverse=True)  # newest first
        removed = 0
        for i, a in enumerate(found):
            created = datetime.fromisoformat(a["created_at"].replace("Z", "+00:00"))
            if created < cutoff or i >= max_assets:
                self._req("DELETE", f"{API}/repos/{self.repo}/releases/assets/{a['id']}")
                removed += 1
        return removed
