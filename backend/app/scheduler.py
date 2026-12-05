"""자동 수집 스케줄러 (제안서 4.3, 7.1, 7.2).

별도 패키지 없이 백엔드 프로세스 안의 백그라운드 스레드로 돈다.
- collect: COLLECT_INTERVAL_MIN(기본 30)분마다 청약홈 수집 → 신규·정정 감지·재매칭·알림
- tick:    1분마다 접수 마감 처리, 방해 금지 시간이 끝난 알림 발송, 정해진 시각의 하루 요약 발송

운영 단계에서는 Celery Beat 같은 별도 스케줄러로 옮기면 되고, 작업 함수(run_collect, run_tick)는 그대로 쓸 수 있다.
"""
from __future__ import annotations

import threading
import time as _time
import traceback
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from sqlalchemy import select

from . import config
from .clock import now_kst
from .db import SessionLocal
from .models import NotificationPreference, SourceSyncStatus, UserProfile

SOURCE = "APPLYHOME_API"
STALE_AFTER = timedelta(hours=2)  # 마지막 성공 후 이 시간이 지나면 신선도 경고 (7.2)
FAILURE_ALERT = 3                 # 연속 실패 이 횟수 이상이면 경고

_collect_lock = threading.Lock()


class AlreadyRunning(Exception):
    pass


def _status(db) -> SourceSyncStatus:
    st = db.get(SourceSyncStatus, SOURCE)
    if st is None:
        st = SourceSyncStatus(source_type=SOURCE, consecutive_failures=0)
        db.add(st)
        db.flush()
    return st


def run_collect(db, days: int = 30, client=None, kakao=None) -> Dict[str, Any]:
    """수집 1회. 수동 [가져오기]와 스케줄러가 같이 쓴다. 동시에 두 번 돌지 않게 잠근다."""
    from .collectors.applyhome import CollectorError, collect
    if not _collect_lock.acquire(blocking=False):
        raise AlreadyRunning("이미 수집이 진행 중입니다. 잠시 뒤 다시 시도하세요.")
    try:
        st = _status(db)
        st.last_attempt_at = now_kst()
        try:
            result = collect(db, days=days, client=client, kakao=kakao).as_dict()
        except Exception as e:  # noqa: BLE001 — 실패도 상태로 기록해야 한다
            db.rollback()
            st = _status(db)
            st.last_attempt_at = now_kst()
            st.consecutive_failures = (st.consecutive_failures or 0) + 1
            st.last_error = str(e) if isinstance(e, CollectorError) else f"{type(e).__name__}: {e}"
            db.commit()
            raise
        st = _status(db)
        st.last_success_at = now_kst()
        st.consecutive_failures = 0
        st.last_error = None
        st.last_result = result
        db.commit()
        return result
    finally:
        _collect_lock.release()


def source_health(db) -> Optional[Dict[str, Any]]:
    st = db.get(SourceSyncStatus, SOURCE)
    if st is None:
        return None
    now = now_kst()
    stale = (st.consecutive_failures or 0) >= FAILURE_ALERT or (
        st.last_success_at is not None and now - st.last_success_at > STALE_AFTER)
    return {
        "source_type": SOURCE,
        "last_attempt_at": st.last_attempt_at.isoformat() if st.last_attempt_at else None,
        "last_success_at": st.last_success_at.isoformat() if st.last_success_at else None,
        "consecutive_failures": st.consecutive_failures or 0,
        "last_error": st.last_error,
        "last_result": st.last_result,
        "stale": stale,
    }


def run_tick(db) -> Dict[str, int]:
    """주기 작업: 마감 처리, 대기 알림 발송, 마감 임박 알림, 실패 메일 재시도, 하루 요약."""
    from .notifications import flush_queued, queue_deadline_alerts, retry_failed, run_daily_digest
    from .services import sweep
    sweep(db)
    flushed = digests = deadline = retried = 0
    now = now_kst()
    for u in db.scalars(select(UserProfile)).all():
        flushed += flush_queued(db, u.user_id)
        deadline += queue_deadline_alerts(db, u.user_id)
        retried += retry_failed(db, u.user_id)
        pref = db.get(NotificationPreference, u.user_id)
        if pref and pref.delivery_mode == "DAILY_DIGEST" and now.time() >= pref.digest_time:
            digests += len(run_daily_digest(db, u.user_id, now.date()))  # 같은 날 두 번은 dedup_key가 막는다
    db.commit()
    return {"flushed": flushed, "digests": digests, "deadline_alerts": deadline, "retried": retried}


class Scheduler:
    def __init__(self):
        self.enabled = config.get("SCHEDULER_ENABLED", "true").lower() != "false"
        self.interval_min = max(5, int(config.get("COLLECT_INTERVAL_MIN", "30") or 30))
        self.collect_days = int(config.get("COLLECT_DAYS", "30") or 30)
        self.jobs: Dict[str, Dict[str, Any]] = {
            "collect": {"next_run": None, "last_run": None, "last_ok": None, "last_message": None},
            "tick": {"next_run": None, "last_run": None, "last_ok": None, "last_message": None},
        }
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._run_now = threading.Event()

    # --- 제어 ---
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        now = now_kst()
        # 켜자마자 한 번 수집하지 않고 1분 뒤 첫 수집 (백엔드 재시작이 잦은 개발 중 API 호출 낭비 방지)
        self.jobs["collect"]["next_run"] = now + timedelta(minutes=1)
        self.jobs["tick"]["next_run"] = now + timedelta(seconds=5)
        self._thread = threading.Thread(target=self._loop, name="cheongyak-scheduler", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        for j in self.jobs.values():
            j["next_run"] = None

    def set_enabled(self, enabled: bool):
        self.enabled = enabled
        self.start() if enabled else self.stop()

    def trigger_collect(self):
        self.jobs["collect"]["next_run"] = now_kst()
        self._run_now.set()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def snapshot(self) -> Dict[str, Any]:
        def ser(j):
            return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in j.items()}
        return {
            "enabled": self.enabled, "running": self.running, "interval_min": self.interval_min,
            "collect_days": self.collect_days, "service_key_set": bool(config.get("DATA_GO_KR_SERVICE_KEY")),
            "jobs": {k: ser(v) for k, v in self.jobs.items()},
        }

    # --- 실행 ---
    def _loop(self):
        while not self._stop.is_set():
            now = now_kst()
            for name, fn, every in (("tick", self._do_tick, timedelta(minutes=1)),
                                    ("collect", self._do_collect, timedelta(minutes=self.interval_min))):
                job = self.jobs[name]
                if job["next_run"] is not None and now >= job["next_run"]:
                    job["last_run"] = now
                    try:
                        job["last_message"] = fn()
                        job["last_ok"] = True
                    except AlreadyRunning as e:
                        job["last_ok"], job["last_message"] = True, str(e)
                    except Exception as e:  # noqa: BLE001 — 스레드가 죽지 않게
                        job["last_ok"], job["last_message"] = False, f"{type(e).__name__}: {e}"
                        traceback.print_exc()
                    job["next_run"] = now_kst() + every
            self._run_now.wait(timeout=1)
            self._run_now.clear()

    def _do_tick(self) -> str:
        with SessionLocal() as db:
            r = run_tick(db)
        return f"마감 처리 완료 · 대기 알림 {r['flushed']}건 발송 · 하루 요약 {r['digests']}건"

    def _do_collect(self) -> str:
        if not config.get("DATA_GO_KR_SERVICE_KEY"):
            return "건너뜀: backend/.env에 DATA_GO_KR_SERVICE_KEY가 없음"
        with SessionLocal() as db:
            r = run_collect(db, days=self.collect_days)
        return (f"가져옴 {r['fetched']} · 신규 {r['new']} · 정정 {r['corrected']} · 변화 없음 {r['unchanged']}"
                f" · 마감 건너뜀 {r['skipped']}" + (f" · 경고 {len(r['errors'])}" if r.get("errors") else ""))


scheduler = Scheduler()
