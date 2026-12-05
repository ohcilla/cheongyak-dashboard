"""시간 처리. MVP는 모든 시각을 한국 시간(Asia/Seoul) 기준 naive datetime으로 저장한다."""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

# 데모·테스트용: CHEONGYAK_NOW=2026-12-09T09:00 처럼 지정하면 그 시각을 "지금"으로 쓴다
_override: datetime | None = None


def set_now(dt: datetime | None) -> None:
    global _override
    _override = dt


def now_kst() -> datetime:
    if _override is not None:
        return _override
    env = os.getenv("CHEONGYAK_NOW")
    if env:
        return datetime.fromisoformat(env)
    return datetime.now(KST).replace(tzinfo=None)


def today_kst() -> date:
    return now_kst().date()


def parse_kst(s: str | None) -> datetime | None:
    """'2026-12-08T17:30:00+09:00' 같은 문자열을 KST naive datetime으로 바꾼다."""
    if not s:
        return None
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is not None:
        dt = dt.astimezone(KST).replace(tzinfo=None)
    return dt
