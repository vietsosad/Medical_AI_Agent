"""Kiểm định khối quy mô và đặc điểm người bệnh (``patient_mix``) của bảng số liệu.

Những chỗ sai thì con số trên màn điều dưỡng nói dối:

1. **Khớp với các con số sẵn có.** ``sessions`` phải bằng ``completed_in_window``
   và tổng mỗi ngày của ``daily_esi`` phải bằng ``daily_volume`` cùng ngày.
2. **Mỗi người một lần trên tháp tuổi.** Người quay lại nhiều phiên không được
   làm tháp lệch; tuổi không rõ không được đoán.
3. **Mức AI đề xuất là mức khẩn nhất** của các atom, như hàng đợi.
4. **Truy vấn LEFT JOIN không làm rơi phiên ẩn danh** -- kiểm trên SQLite thật.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

import src.services.simple_nurse_dashboard as dashboard_module
from src.models.db_models import EHRProfile, SimpleAgentChatSession, User
from src.services.db import POSTGRES_ONLY_TABLES
from src.services.simple_nurse_dashboard import build_nurse_dashboard
from src.services.simple_nurse_patient_mix import (
    AGE_BANDS,
    PATIENT_MIX_ESI_KEYS,
    TOP_CONCEPTS,
    PatientMixRow,
    age_at,
    aggregate_patient_mix,
    load_patient_mix_rows,
)

NOW = datetime(2026, 9, 14, 12, 0, 0)


def _row(
    *,
    completed_at: datetime = NOW - timedelta(hours=2),
    patient_id: str = "acc-1",
    profile_id: str | None = None,
    esi: list[int] | None = None,
    concepts: list[str] | None = None,
    relation: str | None = "SELF",
    age: int | None = None,
    dob: datetime | None = None,
    gender: str | None = None,
    found: bool | None = None,
) -> PatientMixRow:
    return PatientMixRow(
        patient_id=patient_id,
        profile_id=profile_id,
        completed_at=completed_at,
        matched_esi_levels=esi,
        final_concepts=concepts,
        profile_found=profile_id is not None if found is None else found,
        relationship_type=relation if profile_id else None,
        age=age,
        dob=dob,
        gender=gender,
    )


def _band(mix, key: str):
    return next(band for band in mix.age_bands if band.key == key)


def _day(mix, iso: str) -> dict[str, int]:
    point = next(point for point in mix.daily_esi if point.date == iso)
    return {count.key: count.count for count in point.counts}


def test_moi_ngay_chia_theo_muc_khan_nhat_cua_atom_va_du_ngay_rong() -> None:
    mix = aggregate_patient_mix(
        [
            _row(esi=[3, 2]),
            _row(esi=[4]),
            _row(esi=None),
            _row(esi=[5], completed_at=NOW - timedelta(days=3)),
        ],
        NOW,
        7,
    )

    assert len(mix.daily_esi) == 7
    assert mix.daily_esi[0].date == "2026-09-08"
    assert mix.daily_esi[-1].date == "2026-09-14"
    assert [count.key for count in mix.daily_esi[0].counts] == list(PATIENT_MIX_ESI_KEYS)
    today = _day(mix, "2026-09-14")
    assert today["2"] == 1
    assert today["3"] == 0
    assert today["4"] == 1
    assert today["INSUFFICIENT"] == 1
    assert _day(mix, "2026-09-11")["5"] == 1
    assert sum(_day(mix, "2026-09-12").values()) == 0


def test_chi_dem_phien_ket_thuc_trong_cua_so_theo_ngay_utc() -> None:
    mix = aggregate_patient_mix(
        [
            _row(completed_at=datetime(2026, 9, 8, 0, 0)),
            _row(completed_at=datetime(2026, 9, 7, 23, 59)),
        ],
        NOW,
        7,
    )

    assert mix.sessions == 1


def test_thap_tuoi_tinh_moi_ho_so_mot_lan_va_khong_doan_tuoi() -> None:
    mix = aggregate_patient_mix(
        [
            # Người bệnh quay lại ba lần: một ô trên tháp, không phải ba.
            _row(profile_id="p1", age=70, gender="FEMALE"),
            _row(profile_id="p1", age=70, gender="FEMALE", completed_at=NOW - timedelta(days=1)),
            _row(profile_id="p1", age=70, gender="FEMALE", completed_at=NOW - timedelta(days=2)),
            _row(profile_id="p2", age=4, gender="MALE", relation="CHILD"),
            _row(profile_id="p3", age=30, gender=None),
            _row(profile_id="p4", age=None, dob=None, gender="MALE"),
        ],
        NOW,
        14,
    )

    assert mix.profiles == 4
    assert _band(mix, "65-79").female == 1
    assert _band(mix, "0-4").male == 1
    assert _band(mix, "25-44").unspecified == 1
    assert mix.age_unknown == 1
    on_pyramid = sum(band.male + band.female + band.unspecified for band in mix.age_bands)
    assert on_pyramid + mix.age_unknown == mix.profiles


def test_tuoi_tinh_tu_ngay_sinh_tai_luc_ket_thuc_phien() -> None:
    before_birthday = _row(profile_id="p", dob=datetime(1980, 9, 20), completed_at=datetime(2026, 9, 14, 8, 0))
    on_birthday = _row(profile_id="p", dob=datetime(1980, 9, 14), completed_at=datetime(2026, 9, 14, 8, 0))

    assert age_at(before_birthday) == 45
    assert age_at(on_birthday) == 46


def test_ranh_gioi_dai_tuoi_tinh_ca_hai_dau_va_dai_cuoi_khong_co_can_tren() -> None:
    mix = aggregate_patient_mix(
        [
            _row(profile_id="a", age=44, gender="MALE"),
            _row(profile_id="b", age=45, gender="MALE"),
            _row(profile_id="c", age=101, gender="MALE"),
        ],
        NOW,
        14,
    )

    assert [band.key for band in mix.age_bands] == [key for key, _low, _high in AGE_BANDS]
    assert _band(mix, "25-44").male == 1
    assert _band(mix, "45-64").male == 1
    assert _band(mix, "80+").male == 1
    assert _band(mix, "80+").max_age is None


def test_nguoi_khai_dem_theo_phien() -> None:
    mix = aggregate_patient_mix(
        [
            _row(profile_id="me", relation="SELF"),
            _row(profile_id="me", relation="SELF"),
            _row(profile_id="kid", relation="CHILD"),
            _row(profile_id=None),
            # Thẻ đã bị xóa: phiên vẫn còn, nhưng không còn biết khai cho ai.
            _row(profile_id="gone", found=False),
        ],
        NOW,
        14,
    )

    assert mix.narrator.self_reported == 2
    assert mix.narrator.on_behalf == 1
    assert mix.narrator.unlinked == 2
    assert mix.sessions == 5
    assert mix.profiles == 2


def test_tai_khoan_dem_ca_phien_an_danh() -> None:
    mix = aggregate_patient_mix(
        [_row(patient_id="a"), _row(patient_id="a", profile_id="p"), _row(patient_id="b")],
        NOW,
        14,
    )

    assert mix.accounts == 2


def test_trieu_chung_dem_moi_phien_mot_lan_va_dung_ten_tu_corpus() -> None:
    labels = {"C_CHEST_PAIN": "Đau ngực", "C_FEVER": "Sốt"}
    mix = aggregate_patient_mix(
        [
            _row(concepts=["C_CHEST_PAIN", "C_CHEST_PAIN", "C_FEVER"]),
            _row(concepts=["C_CHEST_PAIN"]),
            _row(concepts=["C_UNLABELLED"]),
            _row(concepts=[]),
        ],
        NOW,
        14,
        concept_label=labels.get,
    )

    assert mix.sessions_with_concepts == 3
    assert [(c.concept_id, c.label, c.count) for c in mix.top_concepts] == [
        ("C_CHEST_PAIN", "Đau ngực", 2),
        # Không có tên trong corpus thì giữ nguyên mã, không tự đặt tên.
        ("C_UNLABELLED", "C_UNLABELLED", 1),
        ("C_FEVER", "Sốt", 1),
    ]


def test_hai_ma_cung_ten_gop_mot_dong_va_moi_phien_tinh_mot_lan() -> None:
    """Corpus có hai concept khác mã cùng tên "Bị ngã": màn không được hiện hai dòng trùng tên."""
    labels = {"C_FALL": "Bị ngã", "C_FALL_ELDERLY": "Bị ngã"}
    mix = aggregate_patient_mix(
        [
            _row(concepts=["C_FALL", "C_FALL_ELDERLY"]),
            _row(concepts=["C_FALL_ELDERLY"]),
        ],
        NOW,
        14,
        concept_label=labels.get,
    )

    assert len(mix.top_concepts) == 1
    only = mix.top_concepts[0]
    assert (only.label, only.count) == ("Bị ngã", 2)
    assert only.concept_id == "C_FALL"
    assert only.concept_ids == ["C_FALL", "C_FALL_ELDERLY"]


def test_trieu_chung_chi_tra_so_gioi_han() -> None:
    rows = [_row(concepts=[f"C_{index:02d}"]) for index in range(TOP_CONCEPTS + 3)]
    mix = aggregate_patient_mix(rows, NOW, 14)

    assert len(mix.top_concepts) == TOP_CONCEPTS


def test_cua_so_rong_tra_khung_day_du_toan_so_khong() -> None:
    mix = aggregate_patient_mix([], NOW, 30)

    assert mix.sessions == 0
    assert len(mix.daily_esi) == 30
    assert len(mix.age_bands) == len(AGE_BANDS)
    assert mix.top_concepts == []


# ---------------------------------------------------------------------------
# Chạy thật trên SQLite: LEFT JOIN và khớp với các con số sẵn có
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def db_session(tmp_path) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'patient_mix.db'}")
    tables = [table for table in SQLModel.metadata.sorted_tables if table.name not in POSTGRES_ONLY_TABLES]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: SQLModel.metadata.create_all(sync_conn, tables=tables))
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as session:
        session.add(User(id="acc-1", email="acc1@test.local", full_name="Chủ tài khoản", role="PATIENT"))
        session.add(User(id="acc-2", email="acc2@test.local", full_name="Người khác", role="PATIENT"))
        session.add(EHRProfile(id="me", user_id="acc-1", relationship_type="SELF", age=52, gender="MALE"))
        session.add(EHRProfile(id="kid", user_id="acc-1", relationship_type="CHILD", dob=datetime(2023, 1, 5), gender="FEMALE"))
        await session.commit()
        yield session
    await engine.dispose()


def _chat(session_id: str, *, patient_id: str = "acc-1", profile_id: str | None = None, **fields) -> SimpleAgentChatSession:
    completed_at = fields.pop("completed_at", NOW - timedelta(hours=1))
    status = fields.pop("status", "COMPLETED")
    return SimpleAgentChatSession(
        session_id=session_id,
        patient_id=patient_id,
        profile_id=profile_id,
        status=status,
        initial_message="Đau ngực",
        matched_esi_levels=fields.pop("esi", []),
        final_concepts=fields.pop("concepts", []),
        started_at=(completed_at or NOW) - timedelta(minutes=10),
        completed_at=completed_at if status == "COMPLETED" else None,
        **fields,
    )


@pytest.mark.asyncio
async def test_truy_van_giu_phien_an_danh_va_doc_dung_the_ho_so(db_session: AsyncSession) -> None:
    db_session.add_all(
        [
            _chat("s1", profile_id="me", esi=[2], concepts=["C_CHEST_PAIN"]),
            _chat("s2", profile_id="kid", esi=[4]),
            _chat("s3", patient_id="acc-2"),
            _chat("cu", profile_id="me", completed_at=NOW - timedelta(days=40)),
            _chat("dang-khai", profile_id="me", status="ACTIVE"),
        ]
    )
    await db_session.commit()

    rows = await load_patient_mix_rows(db_session, NOW, 14)
    by_profile = {row.profile_id: row for row in rows}

    assert len(rows) == 3
    assert by_profile[None].profile_found is False
    assert by_profile["me"].age == 52
    assert by_profile["kid"].relationship_type == "CHILD"

    mix = aggregate_patient_mix(rows, NOW, 14)
    assert _band(mix, "0-4").female == 1
    assert _band(mix, "45-64").male == 1
    assert mix.narrator.unlinked == 1


@pytest.mark.asyncio
async def test_bang_so_lieu_co_khoi_quy_mo_khop_cac_con_so_san_co(db_session: AsyncSession, monkeypatch) -> None:
    db_session.add_all(
        [
            _chat("a", profile_id="me", esi=[3]),
            _chat("b", profile_id="kid", esi=[1, 2]),
            _chat("c", patient_id="acc-2", completed_at=NOW - timedelta(days=2)),
            _chat("d", profile_id="me", completed_at=NOW - timedelta(days=30)),
        ]
    )
    await db_session.commit()
    monkeypatch.setattr(dashboard_module, "get_utc_now", lambda: NOW)

    result = await build_nurse_dashboard(db_session, "nurse-1", window_days=14, concept_label=lambda _id: None)

    mix = result.patient_mix
    assert mix is not None
    assert mix.sessions == result.completed_in_window == 3
    volume = {point.date: point.completed for point in result.daily_volume}
    for point in mix.daily_esi:
        assert sum(count.count for count in point.counts) == volume[point.date]
    assert "patient_mix" in result.model_dump(mode="json")
