"""실제 이메일 발송 (Resend HTTPS API).

Render 무료 서버는 SMTP 포트(25/465/587)를 막기 때문에 Gmail SMTP 대신
https://api.resend.com 으로 보낸다. RESEND_API_KEY가 없으면 발송하지 않고(기록만) 넘어간다.

환경 변수
- RESEND_API_KEY : Resend API 키 (없으면 이메일은 기록만 남김)
- MAIL_FROM      : 보내는 사람. 기본 "청약 알림 <onboarding@resend.dev>"
                   (도메인 인증 전에는 Resend 가입 이메일로만 보낼 수 있음)
- APP_URL        : 메일 속 '대시보드 열기' 링크 (예: https://cheongyak.vercel.app)
"""
from __future__ import annotations

import html
from datetime import datetime
from typing import Callable, Optional

import httpx

from . import config

RESEND_URL = "https://api.resend.com/emails"
DEFAULT_FROM = "청약 알림 <onboarding@resend.dev>"

# 테스트에서 실제 발송 대신 호출할 함수: fn(to, subject, html, text) -> id
_test_sender: Optional[Callable[[str, str, str, str], str]] = None


class MailError(Exception):
    pass


def set_test_sender(fn: Optional[Callable[[str, str, str, str], str]]) -> None:
    global _test_sender
    _test_sender = fn


def enabled() -> bool:
    return _test_sender is not None or bool(config.get("RESEND_API_KEY"))


def send_email(to: str, subject: str, html_body: str, text_body: str) -> str:
    if not to or "@" not in to:
        raise MailError("받을 이메일 주소가 올바르지 않습니다")
    if _test_sender is not None:
        return _test_sender(to, subject, html_body, text_body)
    key = config.get("RESEND_API_KEY")
    if not key:
        raise MailError("RESEND_API_KEY가 설정되지 않았습니다")
    payload = {"from": config.get("MAIL_FROM") or DEFAULT_FROM, "to": [to], "subject": subject,
               "html": html_body, "text": text_body}
    try:
        r = httpx.post(RESEND_URL, json=payload, timeout=20,
                       headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as e:
        raise MailError(f"메일 서버에 연결하지 못했습니다: {e.__class__.__name__}")
    if r.status_code >= 300:
        try:
            msg = r.json().get("message") or r.text
        except ValueError:
            msg = r.text
        raise MailError(f"Resend 오류 {r.status_code}: {msg[:200]}")
    return (r.json() or {}).get("id", "")


# ---------- 메일 내용 ----------

def _app_url() -> str:
    return (config.get("APP_URL") or "").rstrip("/")


def _fmt(dt: Optional[datetime]) -> str:
    if not dt:
        return "-"
    wd = "월화수목금토일"[dt.weekday()]
    return f"{dt.month}/{dt.day}({wd}) {dt:%H:%M}"


def _button(url: str, label: str, primary: bool = True) -> str:
    bg, fg = ("#1e3a8a", "#ffffff") if primary else ("#eef2ff", "#1e3a8a")
    return (f'<a href="{html.escape(url)}" style="display:inline-block;margin:4px 6px 4px 0;padding:10px 16px;'
            f'border-radius:8px;background:{bg};color:{fg};text-decoration:none;font-weight:600">{label}</a>')


def layout(title: str, body_html: str, links: list[tuple[str, str]]) -> str:
    buttons = "".join(_button(u, l, i == 0) for i, (u, l) in enumerate(links) if u)
    return f"""<!doctype html><html><body style="margin:0;background:#f1f5f9;font-family:Apple SD Gothic Neo,Malgun Gothic,sans-serif">
<div style="max-width:560px;margin:0 auto;padding:24px">
  <div style="font-size:13px;color:#64748b;margin-bottom:8px">청약 매칭 알림</div>
  <div style="background:#fff;border-radius:12px;padding:24px;border:1px solid #e2e8f0">
    <h1 style="margin:0 0 12px;font-size:18px;color:#0f172a">{html.escape(title)}</h1>
    {body_html}
    <div style="margin-top:16px">{buttons}</div>
  </div>
  <p style="font-size:11px;color:#94a3b8;line-height:1.6;margin-top:12px">
    매칭 결과는 사전 스크리닝용 참고 자료입니다. 최종 자격과 신청은 입주자모집공고문과 청약홈 기준을 따르세요.<br>
    알림을 끄려면 대시보드 &gt; 알림 설정에서 이메일을 해제하세요.
  </p>
</div></body></html>"""


def to_text(title: str, lines: list[str], links: list[tuple[str, str]]) -> str:
    out = [title, ""] + lines + [""] + [f"{l}: {u}" for u, l in links if u]
    return "\n".join(out)
