#!/usr/bin/env python3
"""Read one sanitized backend RunTrace by exact run_id on the deployment host."""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path


def main() -> int:
    run_id = sys.argv[1]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{7,127}", run_id) or ".." in run_id:
        print(json.dumps({"http_status": 400, "error": "invalid run_id"}))
        return 1
    env: dict[str, str] = {}
    env_path = Path("/opt/seasight/.env.production")
    if env_path.is_file():
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                env[key.strip()] = value.strip().strip('"').strip("'")
    base = os.environ.get("SEASIGHT_API_BASE_URL") or env.get(
        "SEASIGHT_API_BASE_URL", "http://127.0.0.1:18000/api/v1"
    )
    base = base.rstrip("/")

    def request(path: str, payload: dict | None = None, token: str = "") -> tuple[int, dict]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(
            base + path,
            data=json.dumps(payload).encode("utf-8") if payload is not None else None,
            headers=headers,
            method="POST" if payload is not None else "GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                body = json.loads(exc.read().decode("utf-8"))
            except Exception:
                body = {}
            return exc.code, body

    token = os.environ.get("SEASIGHT_API_TOKEN", "").strip()
    if not token:
        username = env.get("SEASIGHT_API_USERNAME", "")
        password = env.get("SEASIGHT_API_PASSWORD", "")
        if not username or not password:
            print(json.dumps({"http_status": 0, "error": "backend credentials not configured"}))
            return 1
        status, login = request("/auth/login", {"username": username, "password": password})
        data = login.get("data") if isinstance(login, dict) else None
        token = data.get("access_token", "") if isinstance(data, dict) else ""
        if status != 200 or not token:
            print(json.dumps({"http_status": status, "error": "backend login failed"}))
            return 1
    status, body = request(f"/knowledge/runs/{run_id}", token=token)
    if status != 200:
        print(json.dumps({"http_status": status, "error": "run trace unavailable"}))
        return 1
    print(json.dumps({"http_status": status, "trace": body}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
