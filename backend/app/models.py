"""데이터 모델 (제안서 v2 4.1).

MVP 단순화:
- PostGIS 대신 위도/경도 Float 컬럼을 쓴다.
- JSONB 대신 SQLAlchemy JSON(SQLite에서는 TEXT로 저장)을 쓴다.
- 금액·소득은 구간값이라는 전제를 유지한다. 컬럼 암호화는 운영 단계에서 붙인다.
"""
from __future__ import annotations

from typing import Optional

import uuid
from datetime import date, datetime, time

from sqlalchemy import (JSON, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, String,
                        Time, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .clock import now_kst
from .db import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class UserProfile(Base):
    __tablename__ = "user_profile"

    user_id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    birth_date: Mapped[date] = mapped_column(Date)
    marital_status: Mapped[str] = mapped_column(String, default="SINGLE")  # SINGLE / MARRIED
    marriage_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_household_head: Mapped[bool] = mapped_column(Boolean, default=True)
    household_member_count: Mapped[int] = mapped_column(Integer, default=1)
    dependents_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_homeless: Mapped[bool] = mapped_column(Boolean, default=True)
    is_household_homeless: Mapped[bool] = mapped_column(Boolean, default=True)
    homeless_since_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    has_ever_owned_home: Mapped[bool] = mapped_column(Boolean, default=False)
    household_ever_owned_home: Mapped[bool] = mapped_column(Boolean, default=False)
    has_win_history_5yr: Mapped[bool] = mapped_column(Boolean, default=False)
    residence_region_code: Mapped[str] = mapped_column(String)
    residence_start_date: Mapped[date] = mapped_column(Date)
    account_open_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    deposit_count_confirmed: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    deposit_count_confirmed_at: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_auto_debit: Mapped[bool] = mapped_column(Boolean, default=False)
    deposit_balance_krw: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    deposit_balance_confirmed_at: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    household_income_bracket_pct: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    personal_income_bracket_pct: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    income_tax_paid_years: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    asset_value_krw: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    parent_asset_value_krw: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    vehicle_value_krw: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now_kst, onupdate=now_kst)

    PROFILE_FIELDS = [
        "birth_date", "marital_status", "marriage_date", "is_household_head", "household_member_count",
        "dependents_count", "is_homeless", "is_household_homeless", "homeless_since_date",
        "has_ever_owned_home", "household_ever_owned_home", "has_win_history_5yr", "residence_region_code",
        "residence_start_date", "account_open_date", "deposit_count_confirmed", "deposit_count_confirmed_at",
        "is_auto_debit", "deposit_balance_krw", "deposit_balance_confirmed_at", "household_income_bracket_pct",
        "personal_income_bracket_pct", "income_tax_paid_years", "asset_value_krw", "parent_asset_value_krw",
        "vehicle_value_krw",
    ]

    def as_rule_input(self) -> dict:
        return {f: getattr(self, f) for f in self.PROFILE_FIELDS}


class SubscriptionNotice(Base):
    """공고 — 현재 상태 (v2)."""
    __tablename__ = "subscription_notice"

    notice_id: Mapped[str] = mapped_column(String, primary_key=True)
    source_type: Mapped[str] = mapped_column(String, default="APPLYHOME_API")
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String, default="UPCOMING")  # UPCOMING/OPEN/CLOSED/CANCELLED
    is_corrected: Mapped[bool] = mapped_column(Boolean, default=False)
    source_url: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    last_synced_at: Mapped[datetime] = mapped_column(DateTime, default=now_kst)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    versions: Mapped[list["SubscriptionNoticeVersion"]] = relationship(
        back_populates="notice", order_by="SubscriptionNoticeVersion.notice_version")
    pois: Mapped[list["NoticeAmenityPOI"]] = relationship(back_populates="notice")


class SubscriptionNoticeVersion(Base):
    """공고 버전별 내용 — 추가 전용 (v2 신설)."""
    __tablename__ = "subscription_notice_version"

    notice_id: Mapped[str] = mapped_column(ForeignKey("subscription_notice.notice_id"), primary_key=True)
    notice_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    content_hash: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String)
    housing_type: Mapped[str] = mapped_column(String)  # PUBLIC_SALE / PRIVATE_SALE / PUBLIC_RENTAL
    announcement_date: Mapped[date] = mapped_column(Date)
    supply_categories: Mapped[dict] = mapped_column(JSON)
    has_unparsed_conditions: Mapped[bool] = mapped_column(Boolean, default=False)
    price_summary: Mapped[dict] = mapped_column(JSON)
    total_units: Mapped[int] = mapped_column(Integer)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    address: Mapped[str] = mapped_column(String)
    schedule_timeline: Mapped[dict] = mapped_column(JSON)
    application_deadline: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_kst)

    notice: Mapped[SubscriptionNotice] = relationship(back_populates="versions")


class NoticeAmenityPOI(Base):
    __tablename__ = "notice_amenity_poi"

    poi_id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    notice_id: Mapped[str] = mapped_column(ForeignKey("subscription_notice.notice_id"))
    category: Mapped[str] = mapped_column(String)  # SUBWAY/PARK/SCHOOL/HOSPITAL/COMMERCIAL
    name: Mapped[str] = mapped_column(String)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    walking_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    distance_meters: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_promoted_highlight: Mapped[bool] = mapped_column(Boolean, default=False)

    notice: Mapped[SubscriptionNotice] = relationship(back_populates="pois")


class UserNoticeMatch(Base):
    """사용자×공고 현재 상태 (v2: 열람 버전 필드, latest_evaluation_id 추가)."""
    __tablename__ = "user_notice_match"
    __table_args__ = (UniqueConstraint("user_id", "notice_id"),)

    match_id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("user_profile.user_id"))
    notice_id: Mapped[str] = mapped_column(ForeignKey("subscription_notice.notice_id"))
    latest_evaluation_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    matched_notice_version: Mapped[int] = mapped_column(Integer)
    eligible_categories: Mapped[list] = mapped_column(JSON, default=list)
    eligibility_status: Mapped[str] = mapped_column(String)
    fulfillment_score: Mapped[float] = mapped_column(Float, default=0.0)
    effective_deadline: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    user_decision_state: Mapped[str] = mapped_column(String, default="NOTIFIED")
    viewed_notice_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_viewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    decision_notice_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    notified_at: Mapped[datetime] = mapped_column(DateTime, default=now_kst)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now_kst, onupdate=now_kst)

    notice: Mapped[SubscriptionNotice] = relationship()


class MatchEvaluation(Base):
    """판정 이력 — 추가 전용 (v2 신설)."""
    __tablename__ = "match_evaluation"

    evaluation_id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    match_id: Mapped[str] = mapped_column(ForeignKey("user_notice_match.match_id"), index=True)
    notice_version: Mapped[int] = mapped_column(Integer)
    trigger: Mapped[str] = mapped_column(String)  # NEW_NOTICE/CORRECTION/PROFILE_UPDATE/BACKFILL
    evaluated_at: Mapped[datetime] = mapped_column(DateTime, default=now_kst)
    eligibility_status: Mapped[str] = mapped_column(String)
    eligible_categories: Mapped[list] = mapped_column(JSON)
    eligibility_breakdown: Mapped[dict] = mapped_column(JSON)
    fulfillment_score: Mapped[float] = mapped_column(Float)


class NoticeRevisionLog(Base):
    __tablename__ = "notice_revision_log"

    revision_id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    notice_id: Mapped[str] = mapped_column(ForeignKey("subscription_notice.notice_id"), index=True)
    prev_version: Mapped[int] = mapped_column(Integer)
    new_version: Mapped[int] = mapped_column(Integer)
    changed_fields: Mapped[dict] = mapped_column(JSON)
    detected_at: Mapped[datetime] = mapped_column(DateTime, default=now_kst)


class NoticeRuleOverride(Base):
    """공고문을 보고 사람이 직접 입력한 자격 기준. API 재수집이 덮어쓰지 않는다.

    categories: 공급 유형 목록 전체(API 값 대신 이걸 쓴다). 각 항목의 base_code는 접수 마감 시각을
    가져올 API 쪽 공급 유형 코드다 — 정정으로 마감이 바뀌어도 따라가게 하려는 것.
    """
    __tablename__ = "notice_rule_override"

    notice_id: Mapped[str] = mapped_column(ForeignKey("subscription_notice.notice_id"), primary_key=True)
    categories: Mapped[list] = mapped_column(JSON)
    note: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now_kst, onupdate=now_kst)


class SourceSyncStatus(Base):
    """수집 소스별 상태 (제안서 4.1). 신선도 배너와 장애 감지에 쓴다."""
    __tablename__ = "source_sync_status"

    source_type: Mapped[str] = mapped_column(String, primary_key=True)
    last_attempt_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_success_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    last_result: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)


class NotificationPreference(Base):
    __tablename__ = "notification_preference"

    user_id: Mapped[str] = mapped_column(ForeignKey("user_profile.user_id"), primary_key=True)
    web_push_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    email_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    delivery_mode: Mapped[str] = mapped_column(String, default="IMMEDIATE")  # IMMEDIATE / DAILY_DIGEST
    digest_time: Mapped[time] = mapped_column(Time, default=time(8, 0))
    quiet_hours_start: Mapped[Optional[time]] = mapped_column(Time, nullable=True)
    quiet_hours_end: Mapped[Optional[time]] = mapped_column(Time, nullable=True)
    push_token: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String, nullable=True)


class NotificationLog(Base):
    """알림 발송 로그 (v2: BATCHED 상태, digest_log_id 추가)."""
    __tablename__ = "notification_log"

    log_id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("user_profile.user_id"), index=True)
    notice_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    notice_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    event_type: Mapped[str] = mapped_column(String)
    channel: Mapped[str] = mapped_column(String)  # WEB_PUSH / EMAIL
    dedup_key: Mapped[str] = mapped_column(String, unique=True)
    status: Mapped[str] = mapped_column(String)  # QUEUED / BATCHED / SENT / FAILED
    digest_log_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    message: Mapped[str] = mapped_column(String, default="")
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_kst)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
