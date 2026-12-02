"""Quy mô và đặc điểm người bệnh của bảng số liệu trạm điều phối (khối ``patient_mix``).

Cùng quy tắc nội dung với ``simple_nurse_dashboard``: mọi con số là phép ĐẾM
trực tiếp, không ước lượng, không ngoại suy. Khối này chỉ cộng thêm trường vào
``NurseDashboardDTO``; client cũ bỏ qua được.

TẬP CA
------
Phiên sàng lọc KẾT THÚC trong cửa sổ, chia ngày theo UTC: đúng tập của
``completed_in_window`` và ``daily_volume``. Vì vậy ``sessions`` luôn bằng
``completed_in_window``, và tổng một ngày của ``daily_esi`` luôn bằng
``daily_volume[ngày].completed``. Hai con số cùng tên mà lệch nhau trên cùng
một màn là mất lòng tin vào cả hai.

AI LÀ "NGƯỜI BỆNH"
------------------
Một phiên mở cho đúng một thẻ hồ sơ (``profile_id``, chọn ở ``/start``) hoặc
không cho thẻ nào (phiên ẩn danh). Hệ thống không có định danh người bệnh nào
khác, nên:

- ``profiles`` = số thẻ hồ sơ khác nhau có phiên trong cửa sổ. Một người được
  khai hai thẻ sẽ bị đếm hai lần; không có cách nào biết điều đó từ dữ liệu.
- ``accounts`` = số tài khoản khác nhau đã gửi phiên, kể cả phiên ẩn danh.
- Tháp tuổi × giới đếm MỖI THẺ MỘT LẦN, không đếm theo phiên: người bệnh mạn
  tính quay lại năm lần không được làm tháp lệch về tuổi của họ. Tuổi lấy
  ``EHRProfile.age`` nếu có, không thì tính từ ``dob`` tại lúc kết thúc phiên
  gần nhất của thẻ đó trong cửa sổ. Không có cả hai thì vào ``age_unknown``,
  không đoán.
- ``narrator`` đếm THEO PHIÊN: tự khai cho mình (thẻ ``SELF``), khai hộ người
  thân (thẻ có quan hệ khác), hay không gắn thẻ nào.

TRIỆU CHỨNG
-----------
``final_concepts`` là ảnh chụp concept lúc kết thúc phiên (đã có sẵn trên
bảng phiên, không cần đọc trạng thái engine). Tên hiển thị do route truyền vào
(``concept_label``), theo đúng quy ước của ``answer_hints.recorded_symptoms``:
bí danh tiếng Việt đầu tiên của corpus. Không có corpus thì để nguyên mã
concept, không tự đặt tên.

Đếm theo TÊN HIỂN THỊ, không theo mã: corpus có những concept khác mã nhưng
cùng bí danh đầu (ví dụ hai concept cùng tên "Bị ngã"). Đếm theo mã thì màn
điều dưỡng hiện hai dòng giống hệt nhau với hai con số khác nhau. Mỗi phiên
tính một lần cho mỗi tên, kể cả khi phiên đó mang cả hai mã.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from datetime import date, datetime, time, timedelta
from typing import Literal, NamedTuple

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from src.models.db_models import EHRProfile, SimpleAgentChatSession

#: Số triệu chứng hay gặp nhất được trả ra.
TOP_CONCEPTS = 8

#: Dải tuổi của tháp, (khóa, tuổi nhỏ nhất, tuổi lớn nhất hoặc None = không có
#: cận trên). Ranh giới theo nhóm tuổi thường dùng trong thống kê y tế: trẻ nhỏ,
#: trẻ em, thanh thiếu niên, người trưởng thành, trung niên, cao tuổi, rất cao tuổi.
AGE_BANDS: tuple[tuple[str, int, int | None], ...] = (
    ("0-4", 0, 4),
    ("5-14", 5, 14),
    ("15-24", 15, 24),
    ("25-44", 25, 44),
    ("45-64", 45, 64),
    ("65-79", 65, 79),
    ("80+", 80, None),
)

PatientMixEsiKey = Literal["1", "2", "3", "4", "5", "INSUFFICIENT"]
PATIENT_MIX_ESI_KEYS: tuple[PatientMixEsiKey, ...] = ("1", "2", "3", "4", "5", "INSUFFICIENT")

SexKey = Literal["MALE", "FEMALE", "UNSPECIFIED"]


# ---------------------------------------------------------------------------
# DTO
# ---------------------------------------------------------------------------


class EsiCountDTO(BaseModel):
    key: PatientMixEsiKey = Field(description="Mức AI đề xuất '1'..'5', hoặc 'INSUFFICIENT' = chưa đủ dữ liệu")
    count: int


class DailyEsiPointDTO(BaseModel):
    date: str = Field(description="Ngày theo UTC, YYYY-MM-DD; trùng ngày của daily_volume")
    counts: list[EsiCountDTO] = Field(description="Luôn đủ sáu khóa, ESI 1 tới 5 rồi INSUFFICIENT")


class AgeBandDTO(BaseModel):
    key: str = Field(description="Khóa dải tuổi, ví dụ '25-44' hoặc '80+'")
    min_age: int
    max_age: int | None = Field(description="Tính cả mốc này; null = không có cận trên")
    male: int
    female: int
    unspecified: int = Field(description="Hồ sơ có tuổi nhưng không ghi giới, hoặc ghi giới khác")


class NarratorDTO(BaseModel):
    self_reported: int = Field(description="Phiên gắn thẻ hồ sơ của chính chủ tài khoản (SELF)")
    on_behalf: int = Field(description="Phiên gắn thẻ hồ sơ của người thân")
    unlinked: int = Field(description="Phiên không gắn thẻ hồ sơ nào, hoặc thẻ đã bị xóa")


class ConceptCountDTO(BaseModel):
    concept_id: str = Field(description="Mã nhỏ nhất trong các concept mang tên này; dùng làm khóa ổn định")
    concept_ids: list[str] = Field(description="Mọi mã concept được gộp dưới tên này, xếp tăng dần")
    label: str = Field(description="Bí danh tiếng Việt đầu tiên của corpus; không có corpus thì là concept_id")
    count: int = Field(description="Số phiên có ít nhất một concept mang tên này lúc kết thúc")


class PatientMixDTO(BaseModel):
    """Quy mô và đặc điểm người bệnh trong cửa sổ -- xem ghi chú đầu module."""

    sessions: int = Field(description="Phiên kết thúc trong cửa sổ; trùng completed_in_window")
    accounts: int = Field(description="Tài khoản khác nhau đã gửi các phiên đó, kể cả phiên ẩn danh")
    profiles: int = Field(description="Thẻ hồ sơ khác nhau có phiên; mỗi thẻ là một người được khai")
    narrator: NarratorDTO
    daily_esi: list[DailyEsiPointDTO] = Field(description="Đủ window_days ngày liên tục theo UTC, kể cả ngày rỗng")
    age_bands: list[AgeBandDTO] = Field(description="Luôn đủ bảy dải, nhỏ tới lớn; mỗi thẻ hồ sơ tính một lần")
    age_unknown: int = Field(description="Thẻ hồ sơ không ghi tuổi lẫn ngày sinh")
    sessions_with_concepts: int = Field(description="Phiên có ít nhất một concept; mẫu số của top_concepts")
    top_concepts: list[ConceptCountDTO] = Field(
        description=f"Tối đa {TOP_CONCEPTS} concept gặp ở nhiều phiên nhất, nhiều tới ít"
    )


# ---------------------------------------------------------------------------
# Đọc
# ---------------------------------------------------------------------------


class PatientMixRow(NamedTuple):
    """Một phiên kết thúc, cùng các cột của thẻ hồ sơ nó gắn (``None`` khi không gắn)."""

    patient_id: str
    profile_id: str | None
    completed_at: datetime
    matched_esi_levels: list[int] | None
    final_concepts: list[str] | None
    profile_found: bool
    relationship_type: str | None
    age: int | None
    dob: datetime | None
    gender: str | None


_PATIENT_MIX_COLUMNS = (
    SimpleAgentChatSession.patient_id,
    SimpleAgentChatSession.profile_id,
    SimpleAgentChatSession.completed_at,
    SimpleAgentChatSession.matched_esi_levels,
    SimpleAgentChatSession.final_concepts,
    EHRProfile.id,
    EHRProfile.relationship_type,
    EHRProfile.age,
    EHRProfile.dob,
    EHRProfile.gender,
)


async def load_patient_mix_rows(session: AsyncSession, now: datetime, window_days: int) -> list[PatientMixRow]:
    """Phiên COMPLETED kết thúc từ 0:00 UTC ngày đầu cửa sổ, kèm thẻ hồ sơ qua LEFT JOIN.

    Chỉ đọc mười cột, không đọc nội dung hội thoại. Phép lọc chính xác theo
    ngày vẫn do ``aggregate_patient_mix`` làm.
    """
    since = datetime.combine(now.date() - timedelta(days=window_days - 1), time.min)
    result = await session.execute(
        select(*_PATIENT_MIX_COLUMNS)
        .select_from(SimpleAgentChatSession)
        .join(EHRProfile, EHRProfile.id == SimpleAgentChatSession.profile_id, isouter=True)
        .where(SimpleAgentChatSession.status == "COMPLETED")
        .where(SimpleAgentChatSession.completed_at >= since)
    )
    rows: list[PatientMixRow] = []
    for patient_id, profile_id, completed_at, levels, concepts, found_id, relation, age, dob, gender in result.all():
        rows.append(
            PatientMixRow(
                patient_id=patient_id,
                profile_id=profile_id,
                completed_at=completed_at,
                matched_esi_levels=levels,
                final_concepts=concepts,
                profile_found=found_id is not None,
                relationship_type=relation,
                age=age,
                dob=dob,
                gender=gender,
            )
        )
    return rows


# ---------------------------------------------------------------------------
# Đếm
# ---------------------------------------------------------------------------


def esi_key_of(levels: Sequence[int] | None) -> PatientMixEsiKey:
    """Mức AI đề xuất là mức khẩn nhất của các atom, như hàng đợi; không có thì chưa đủ dữ liệu."""
    if not levels:
        return "INSUFFICIENT"
    return PATIENT_MIX_ESI_KEYS[min(levels) - 1]


def age_at(row: PatientMixRow) -> int | None:
    """Tuổi ghi trên thẻ; không có thì tính tròn năm từ ngày sinh tại lúc kết thúc phiên."""
    if row.age is not None:
        return row.age if row.age >= 0 else None
    if row.dob is None:
        return None
    born = row.dob.date()
    on = row.completed_at.date()
    years = on.year - born.year - ((on.month, on.day) < (born.month, born.day))
    return years if years >= 0 else None


def sex_of(gender: str | None) -> SexKey:
    value = (gender or "").strip().upper()
    if value in {"MALE", "M", "NAM"}:
        return "MALE"
    if value in {"FEMALE", "F", "NU", "NỮ"}:
        return "FEMALE"
    return "UNSPECIFIED"


def age_band_index(age: int) -> int:
    for index, (_key, low, high) in enumerate(AGE_BANDS):
        if age >= low and (high is None or age <= high):
            return index
    return len(AGE_BANDS) - 1


def aggregate_patient_mix(
    rows: Sequence[PatientMixRow],
    now: datetime,
    window_days: int,
    concept_label: Callable[[str], str | None] | None = None,
) -> PatientMixDTO:
    today = now.date()
    window_start = today - timedelta(days=window_days - 1)

    def in_window(moment: datetime | None) -> bool:
        return moment is not None and window_start <= moment.date() <= today

    kept = [row for row in rows if in_window(row.completed_at)]

    def label_of(concept_id: str) -> str:
        label = concept_label(concept_id) if concept_label else None
        return label or concept_id

    by_day: dict[date, Counter[str]] = {}
    narrator: Counter[str] = Counter()
    label_counter: Counter[str] = Counter()
    ids_by_label: dict[str, set[str]] = {}
    sessions_with_concepts = 0
    # Thẻ hồ sơ -> phiên kết thúc gần nhất của thẻ đó trong cửa sổ.
    latest_by_profile: dict[str, PatientMixRow] = {}

    for row in kept:
        by_day.setdefault(row.completed_at.date(), Counter())[esi_key_of(row.matched_esi_levels)] += 1

        if not row.profile_id or not row.profile_found:
            narrator["unlinked"] += 1
        elif (row.relationship_type or "SELF").upper() == "SELF":
            narrator["self"] += 1
        else:
            narrator["behalf"] += 1

        concepts = set(row.final_concepts or [])
        if concepts:
            sessions_with_concepts += 1
            labels: set[str] = set()
            for concept_id in concepts:
                label = label_of(concept_id)
                labels.add(label)
                ids_by_label.setdefault(label, set()).add(concept_id)
            label_counter.update(labels)

        if row.profile_id and row.profile_found:
            current = latest_by_profile.get(row.profile_id)
            if current is None or row.completed_at > current.completed_at:
                latest_by_profile[row.profile_id] = row

    band_counts: list[Counter[str]] = [Counter() for _ in AGE_BANDS]
    age_unknown = 0
    for row in latest_by_profile.values():
        age = age_at(row)
        if age is None:
            age_unknown += 1
            continue
        band_counts[age_band_index(age)][sex_of(row.gender)] += 1

    daily = []
    for offset in range(window_days):
        day = window_start + timedelta(days=offset)
        counter = by_day.get(day, Counter())
        daily.append(
            DailyEsiPointDTO(
                date=day.isoformat(),
                counts=[EsiCountDTO(key=key, count=counter[key]) for key in PATIENT_MIX_ESI_KEYS],
            )
        )

    # Nhiều phiên trước, cùng số phiên thì theo tên: thứ tự ổn định giữa hai lần làm mới.
    top = sorted(label_counter.items(), key=lambda item: (-item[1], item[0]))[:TOP_CONCEPTS]

    return PatientMixDTO(
        sessions=len(kept),
        accounts=len({row.patient_id for row in kept}),
        profiles=len(latest_by_profile),
        narrator=NarratorDTO(
            self_reported=narrator["self"],
            on_behalf=narrator["behalf"],
            unlinked=narrator["unlinked"],
        ),
        daily_esi=daily,
        age_bands=[
            AgeBandDTO(
                key=key,
                min_age=low,
                max_age=high,
                male=counts["MALE"],
                female=counts["FEMALE"],
                unspecified=counts["UNSPECIFIED"],
            )
            for (key, low, high), counts in zip(AGE_BANDS, band_counts, strict=True)
        ],
        age_unknown=age_unknown,
        sessions_with_concepts=sessions_with_concepts,
        top_concepts=[
            ConceptCountDTO(
                concept_id=min(ids_by_label[label]),
                concept_ids=sorted(ids_by_label[label]),
                label=label,
                count=count,
            )
            for label, count in top
        ],
    )


async def build_patient_mix(
    session: AsyncSession,
    now: datetime,
    window_days: int,
    concept_label: Callable[[str], str | None] | None = None,
) -> PatientMixDTO:
    rows = await load_patient_mix_rows(session, now, window_days)
    return aggregate_patient_mix(rows, now, window_days, concept_label=concept_label)
