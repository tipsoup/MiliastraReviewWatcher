"""Non-blocking HTTP Webhook push sender with optional Feishu/DingTalk HMAC signing and response validation."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Optional

from ..core.config import WebhookConfig
from ..core.history import format_duration
from ..core.models import AlertEvent


WEBHOOK_PROVIDERS: dict[str, tuple[str, str]] = {
    "feishu": ("飞书机器人 (Feishu)", "https://open.feishu.cn/open-apis/bot/v2/hook/..."),
    "dingtalk": ("钉钉机器人 (DingTalk)", "https://oapi.dingtalk.com/robot/send?access_token=..."),
    "wecom": ("企业微信机器人 (WeCom)", "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..."),
    "bark": ("Bark (iOS 推送)", "https://api.day.app/你的Key"),
    "discord": ("Discord Webhook", "https://discord.com/api/webhooks/..."),
    "custom": ("自定义 JSON POST", "https://example.com/webhook"),
}


def compute_feishu_sign(timestamp_sec: str, secret: str) -> str:
    string_to_sign = f"{timestamp_sec}\n{secret}".encode("utf-8")
    digest = hmac.new(string_to_sign, b"", digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def compute_dingtalk_sign(timestamp_ms: str, secret: str) -> str:
    string_to_sign = f"{timestamp_ms}\n{secret}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), string_to_sign, digestmod=hashlib.sha256).digest()
    return urllib.parse.quote_plus(base64.b64encode(digest).decode("utf-8"))


def build_webhook_payload(
    provider: str,
    title: str,
    body: str,
    event: Optional[AlertEvent] = None,
    secret: str = "",
    timestamp_sec: Optional[int] = None,
) -> dict:
    """Build provider-specific JSON payload (with optional Feishu HMAC signature)."""
    if provider == "feishu":
        payload: dict = {
            "msg_type": "text",
            "content": {"text": f"{title}\n{body}"},
        }
        if secret:
            ts = str(int(timestamp_sec if timestamp_sec is not None else time.time()))
            payload["timestamp"] = ts
            payload["sign"] = compute_feishu_sign(ts, secret)
        return payload

    if provider == "dingtalk":
        return {"msgtype": "text", "text": {"content": f"{title}\n{body}"}}

    if provider == "wecom":
        return {"msgtype": "text", "text": {"content": f"{title}\n{body}"}}

    if provider == "discord":
        return {"content": f"**{title}**\n{body}"}

    if provider == "bark":
        return {"title": title, "body": body, "group": "千星奇域审核提示"}

    return {
        "title": title,
        "message": body,
        "kind": event.kind if event else "approved",
        "stage": event.stage_name if event else "",
        "items": event.items if event else [],
        "wait_seconds": event.wait_seconds if event else None,
    }


def _validate_provider_response(provider: str, status_code: int, raw_body: str) -> tuple[bool, str]:
    if not (200 <= status_code < 300):
        return False, f"HTTP {status_code}"
    if not raw_body.strip():
        return True, f"HTTP {status_code} 推送成功"
    try:
        data = json.loads(raw_body)
    except Exception:
        return True, f"HTTP {status_code} 推送成功"

    if not isinstance(data, dict):
        return True, f"HTTP {status_code} 推送成功"

    if provider == "feishu":
        code = data.get("code", data.get("StatusCode"))
        if code is not None and int(code) != 0:
            msg = data.get("msg", data.get("StatusMessage", "未知错误"))
            return False, f"飞书返回错误 ({code}): {msg}"
    elif provider in ("dingtalk", "wecom"):
        errcode = data.get("errcode")
        if errcode is not None and int(errcode) != 0:
            return False, f"接口返回错误 ({errcode}): {data.get('errmsg', '未知错误')}"
    elif provider == "bark":
        code = data.get("code")
        if code is not None and int(code) != 200:
            return False, f"Bark 返回错误 ({code}): {data.get('message', '未知错误')}"

    return True, f"HTTP {status_code} 推送成功"


def send_webhook_sync(cfg: WebhookConfig, event: AlertEvent) -> tuple[bool, str]:
    """Send HTTP JSON POST synchronously and validate provider response."""
    url = (cfg.url or "").strip()
    if not url:
        return False, "未填写 Webhook URL"

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False, "Webhook URL 格式无效（需以 http:// 或 https:// 开头）"

    secret = (getattr(cfg, "secret", "") or "").strip()
    if cfg.provider == "dingtalk" and secret:
        ts_ms = str(int(time.time() * 1000))
        sig = compute_dingtalk_sign(ts_ms, secret)
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}timestamp={ts_ms}&sign={sig}"

    title = (cfg.custom_title or "千星奇域审核提示").strip()
    wait_part = f"\n等待耗时：{format_duration(event.wait_seconds)}" if event.wait_seconds is not None else ""
    body = f"{event.message}{wait_part}"

    payload = build_webhook_payload(cfg.provider, title, body, event, secret=secret)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "MiliastraReviewWatcher/2.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=max(1.0, float(cfg.timeout_sec))) as resp:
            code = int(getattr(resp, "status", 200))
            raw = resp.read().decode("utf-8", errors="replace")
            return _validate_provider_response(cfg.provider, code, raw)
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}: {exc.reason}"
    except Exception as exc:
        return False, f"推送失败: {exc}"


def send_webhook_async(
    cfg: WebhookConfig,
    event: AlertEvent,
    callback: Optional[Callable[[bool, str], None]] = None,
) -> None:
    def _job() -> None:
        ok, msg = send_webhook_sync(cfg, event)
        if callback is not None:
            callback(ok, msg)

    threading.Thread(target=_job, daemon=True).start()
