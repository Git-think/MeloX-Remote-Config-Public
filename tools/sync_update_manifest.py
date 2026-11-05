#!/usr/bin/env python3
"""Keep v1/update.json pointed at the newest stable fork release.

The Android updater normally reads the GitHub Releases API. When that API is
blocked or rate-limited it falls back to this static manifest, so the file must
name the same APK (and digest) as the newest non-prerelease release of
Git-think/MeloX-Android. Run from the repository root; the file is only written
when its content actually changes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
from pathlib import Path

REPO = "Git-think/MeloX-Android"
RELEASES_URL = f"https://api.github.com/repos/{REPO}/releases?per_page=100"
PAGE_PREFIX = f"https://github.com/{REPO}/releases/"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
MANIFEST = Path("v1/update.json")
VERSION_RE = re.compile(r"^(?:android-)?v?(\d+)\.(\d+)\.(\d+)$")
USER_AGENT = "MeloX-Remote-Config-Public"


def _headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _get_json(url: str):
    request = urllib.request.Request(url, headers=_headers())
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def _asset_sha256(asset: dict) -> str:
    digest = asset.get("digest") or ""
    if digest.startswith("sha256:"):
        return digest.removeprefix("sha256:").lower()

    # Older assets may not carry the API digest. Hash the public download once
    # instead of leaving the manifest without an integrity value.
    request = urllib.request.Request(asset["browser_download_url"], headers=_headers())
    hasher = hashlib.sha256()
    with urllib.request.urlopen(request, timeout=180) as response:
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def _apk_assets(release: dict) -> list[dict]:
    return [
        asset
        for asset in release.get("assets") or []
        if (asset.get("name") or "").lower().endswith(".apk")
        and (asset.get("browser_download_url") or "").startswith(DOWNLOAD_PREFIX)
    ]


def _latest_stable_release() -> tuple[str, dict]:
    candidates = []
    for release in _get_json(RELEASES_URL):
        if release.get("draft") or release.get("prerelease"):
            continue
        tag = (release.get("tag_name") or "").strip()
        match = VERSION_RE.match(tag)
        if not match:
            continue
        page_url = (release.get("html_url") or "").strip()
        if not page_url.startswith(PAGE_PREFIX):
            continue
        if not _apk_assets(release):
            # A release can be visible while its APK is still uploading; keep
            # the previous version instead of failing the whole sync.
            continue
        version = tuple(int(part) for part in match.groups())
        candidates.append((version, release.get("published_at") or "", release))
    if not candidates:
        raise SystemExit("No stable release with an APK found for " + REPO)
    _, _, release = max(candidates, key=lambda item: (item[0], item[1]))
    return (release.get("tag_name") or "").strip(), release


def _select_apk(tag: str, release: dict) -> dict:
    assets = _apk_assets(release)
    expected = f"MeloX-Android-{tag}.apk"
    for asset in assets:
        if asset.get("name") == expected:
            return asset
    return assets[0]


def main() -> int:
    tag, release = _latest_stable_release()
    asset = _select_apk(tag, release)
    apk_url = (asset.get("browser_download_url") or "").strip()
    if not apk_url.startswith(DOWNLOAD_PREFIX):
        raise SystemExit(f"Release {tag} APK URL is outside the fork downloads prefix")

    name = (release.get("name") or "").strip() or f"MeloX Android {tag}"
    manifest = {
        "version": tag,
        "name": name,
        "notes": f"{name}：已同步上游更新，包含本 fork 的第三方音源与播放修复。",
        "pageUrl": (release.get("html_url") or "").strip(),
        "apkUrl": apk_url,
        "apkName": (asset.get("name") or "").strip(),
        "publishedAt": release.get("published_at") or "",
        "sha256": _asset_sha256(asset),
    }

    text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    if MANIFEST.exists() and MANIFEST.read_text(encoding="utf-8") == text:
        print(f"{MANIFEST} is already current for {tag}")
        return 0
    MANIFEST.write_text(text, encoding="utf-8", newline="\n")
    print(f"Updated {MANIFEST} for {tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
