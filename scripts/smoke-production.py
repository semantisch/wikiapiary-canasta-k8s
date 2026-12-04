#!/usr/bin/env python3
"""Wait for the repo-configured WikiApiary host to become healthy and cached."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from http.client import HTTPException
from html.parser import HTMLParser
import json
from pathlib import Path
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse, urljoin
from urllib.request import Request, urlopen

import yaml


USER_AGENT = "WikiApiary-GitOps-Smoke/1.0 (+https://github.com/semantisch/wikiapiary-canasta-k8s)"


def request(url: str) -> tuple[bytes, Any]:
    http_request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(http_request, timeout=20) as response:  # noqa: S310 - configured HTTPS host
        return response.read(), response.headers


def request_json(url: str) -> tuple[Any, Any]:
    payload, headers = request(url)
    try:
        return json.loads(payload), headers
    except (ValueError, UnicodeError) as error:
        content_type = headers.get("Content-Type", "unknown")
        raise RuntimeError(
            f"{url} returned non-JSON content ({content_type}); "
            "check the edge proxy and application readiness"
        ) from error


class SkinAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.styles = []
        self.scripts = []
        self.logos = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "link" and attrs.get("rel") == "stylesheet":
            href = attrs.get("href", "")
            if "/w/load.php?" in href:
                self.styles.append(href)
        if tag == "script" and "/w/load.php?" in attrs.get("src", ""):
            self.scripts.append(attrs["src"])
        if tag == "img" and "WikiApiary_" in attrs.get("src", ""):
            self.logos.append(attrs["src"])


def verify_skin(origin: str, markup: bytes) -> None:
    assets = SkinAssets()
    assets.feed(markup.decode("utf-8"))
    if not assets.styles or not assets.scripts or not assets.logos:
        raise RuntimeError("homepage is missing native skin styles, scripts or logo")
    native_style = False
    for source in dict.fromkeys(assets.styles + assets.scripts + assets.logos):
        url = urljoin(origin, source)
        if urlparse(url).netloc != urlparse(origin).netloc:
            raise RuntimeError(f"skin asset points at another host: {url}")
        payload, headers = request(url)
        content_type = headers.get("Content-Type", "").split(";")[0]
        if source in assets.styles:
            if content_type != "text/css":
                raise RuntimeError(f"skin stylesheet returned {content_type}: {url}")
            if b".skin-foreground" in payload and b"--wa-brand" in payload:
                native_style = True
        elif source in assets.scripts:
            if content_type not in ("text/javascript", "application/javascript") or b"mw.loader" not in payload:
                raise RuntimeError(f"skin startup script is invalid: {url}")
        elif not content_type.startswith("image/") or len(payload) < 100:
            raise RuntimeError(f"WikiApiary logo is invalid: {url}")
    if not native_style:
        raise RuntimeError("skin stylesheet does not contain the native WikiApiary design")


def configured_hosts(values_path: Path) -> list[str]:
    values = yaml.safe_load(values_path.read_text(encoding="utf-8"))
    host = values.get("site", {}).get("primaryHost")
    aliases = values.get("site", {}).get("additionalHosts", [])
    retained_hosts = values.get("ingress", {}).get("edge", {}).get("tlsHosts", [])
    if not isinstance(host, str) or not host:
        raise RuntimeError("values file has no site.primaryHost")
    if not isinstance(aliases, list) or not all(isinstance(item, str) for item in aliases):
        raise RuntimeError("site.additionalHosts must contain hostnames")
    if not isinstance(retained_hosts, list) or not all(
        isinstance(item, str) for item in retained_hosts
    ):
        raise RuntimeError("ingress.edge.tlsHosts must contain hostnames")
    return list(dict.fromkeys([host, *aliases, *retained_hosts]))


def smoke(host: str) -> str:
    origin = f"https://{host}"
    api_query = urlencode(
        {
            "action": "query",
            "meta": "siteinfo",
            "siprop": "general",
            "format": "json",
        }
    )
    api_payload, _ = request_json(f"{origin}/w/api.php?{api_query}")
    general = api_payload["query"]["general"]
    if general.get("sitename") != "WikiApiary":
        raise RuntimeError(f"unexpected sitename: {general.get('sitename')!r}")
    reported_host = urlparse(general.get("base", "")).hostname
    if reported_host != host:
        raise RuntimeError(f"MediaWiki reports canonical host {reported_host!r}, expected {host!r}")

    _, first_headers = request(f"{origin}/wiki/Main_Page")
    homepage, second_headers = request(f"{origin}/wiki/Main_Page")
    cache_status = second_headers.get("X-WikiApiary-Cache", "").upper()
    cache_control = second_headers.get("Cache-Control", "").lower()
    if cache_status != "HIT":
        first_status = first_headers.get("X-WikiApiary-Cache", "unknown")
        raise RuntimeError(
            f"homepage cache did not reach HIT (first={first_status}, second={cache_status or 'missing'})"
        )
    if "no-store" in cache_control or "private" in cache_control:
        raise RuntimeError(f"homepage is not publicly cacheable: {cache_control!r}")

    verify_skin(origin, homepage)

    cache_health, cache_health_headers = request_json(f"{origin}/healthz/cache")
    if cache_health_headers.get("Cache-Control", "").lower() != "no-store":
        raise RuntimeError("cache health response must not be cached")
    if cache_health.get("status") != "ok" or cache_health.get("failed") != 0:
        raise RuntimeError(f"cache automation reports degraded: {cache_health!r}")
    generated_at = datetime.fromisoformat(str(cache_health["generatedAt"]).replace("Z", "+00:00"))
    age_seconds = (datetime.now(timezone.utc) - generated_at).total_seconds()
    if age_seconds < -60 or age_seconds > 1200:
        raise RuntimeError(f"cache automation heartbeat is {age_seconds:.0f}s old")
    return f"{origin} reports WikiApiary, native skin assets, cache HIT, and healthy cache automation"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--values", type=Path, default=Path("values/prod.yaml"))
    parser.add_argument("--attempts", type=int, default=30)
    parser.add_argument("--delay", type=int, default=20)
    args = parser.parse_args()

    hosts = configured_hosts(args.values)
    last_error: Exception | None = None
    for attempt in range(1, args.attempts + 1):
        try:
            results = [smoke(host) for host in hosts]
            print("production smoke passed: " + "; ".join(results))
            return
        except (
            HTTPError, URLError, TimeoutError, ConnectionError, HTTPException,
            KeyError, ValueError, RuntimeError,
        ) as error:
            last_error = error
            print(f"attempt {attempt}/{args.attempts} not ready: {error}", flush=True)
            if attempt < args.attempts:
                time.sleep(args.delay)
    raise SystemExit(f"production smoke failed after {args.attempts} attempts: {last_error}")


if __name__ == "__main__":
    main()
