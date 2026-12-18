"""Optional free push alerts via ntfy.sh and/or a Telegram bot."""
from __future__ import annotations

import os

import requests

from .common import USER_AGENT, log


def _site_url() -> str:
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner.lower()}.github.io/{name}/"
    return ""


def send(kind: str, newly_strong: list[dict], cfg: dict) -> list[str]:
    """`newly_strong` items: {symbol, name, label, score}. Returns warnings."""
    a = cfg.get("alerts", {})
    warnings: list[str] = []
    if not a.get("enabled") or not newly_strong:
        return warnings
    items = [x for x in newly_strong if x["label"] in a.get("labels", [])]
    if not items:
        return warnings
    items.sort(key=lambda x: -abs(x["score"]))
    shown = items[: a.get("max_items_per_message", 25)]
    title = f"{len(items)} new Strong {kind} signal{'s' if len(items) != 1 else ''}"
    lines = [f"{'🟢' if x['score'] > 0 else '🔴'} {x['symbol']} {x['label']} ({x['score']:+d})" for x in shown]
    if len(items) > len(shown):
        lines.append(f"…and {len(items) - len(shown)} more")
    body = "\n".join(lines)
    url = _site_url()

    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if topic:
        try:
            headers = {"Title": title.encode("utf-8"), "Tags": "chart_with_upwards_trend", "User-Agent": USER_AGENT}
            if url:
                headers["Click"] = url
            server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
            r = requests.post(f"{server}/{topic}", data=body.encode("utf-8"), headers=headers, timeout=15)
            r.raise_for_status()
            log.info("ntfy alert sent (%d items)", len(items))
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"ntfy alert failed: {exc}")

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if token and chat:
        try:
            text = f"{title}\n\n{body}" + (f"\n\n{url}" if url else "")
            r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                              json={"chat_id": chat, "text": text, "disable_web_page_preview": True}, timeout=15)
            r.raise_for_status()
            log.info("Telegram alert sent (%d items)", len(items))
        except Exception:  # noqa: BLE001
            warnings.append("Telegram alert failed (check TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID)")
    return warnings
