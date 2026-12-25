"""Findings that share a word with what the patient said and are not what was said.

Four readings came back in every run over the development openings (24/12/2026):

- "da bìu chuyển tím đen, chắc chỉ bầm thôi" became bluish skin, which alone
  proves ESI 1, so a man with a bruise was told to call 115;
- "rát như bị bỏng", about an insect, became a burn;
- "con gái em mới sinh được 6 ngày" became a mother after birth, and the
  baby's blood pressure was asked for;
- "đau cổ" after a crash became a stiff neck.

Each is refused only when its own misleading words are there and nothing else
in the conversation states the finding. The question then stays open, so a
wrong refusal costs one question; a wrong finding could cost the level.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass


def _words(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)(?:{pattern})(?!\w)")


_CLAUSE_END = re.compile(r"[.,;!?\n]+")

_BRUISE = _words(r"(?:vết |mảng |đốm )?(?:bầm(?: tím)?(?: đen)?|tím bầm|thâm tím|tụ máu)")
_DARK_PATCH = _words(r"tím đen")
_BLUE = _words(r"tím|tái|xanh(?! xao)|xám")
#: Where blue skin means too little oxygen rather than a knock.
_BLUE_PLACE = _words(r"môi|mặt|lưỡi|móng(?: tay| chân)?|đầu ngón(?: tay| chân)?|người|toàn thân|da dẻ")
_BLUE_ALL_OVER = _words(
    r"tím tái|tái tím|tím ngắt|tím lịm|xanh tím|tím xanh|xanh tái|tái xanh|tái mét|tái nhợt"
    r"|da(?: \w+)? (?:tái|xám|xanh(?! xao))"
)

_LIKE_A_BURN = _words(r"(?:như|giống|kiểu|tựa)(?: \w+){0,2} (?:bỏng|phỏng)")
_BURN_OR_ITS_CAUSE = _words(
    r"bỏng|phỏng|cháy|lửa|nóng|sôi|nắng|điện|hơi nước|ủi|pô|bô|lò|bếp|than|dầu|mỡ|xăng|gas|pháo|xông|chườm|sưởi|laser"
    r"|axit|acid|xút|vôi|xi măng|hóa chất|hoá chất"
)

_BABY_JUST_BORN = _words(
    r"(?:con|bé|cháu|em bé)(?: (?:gái|trai|út|đầu lòng|em|e|tôi|tui|mình|anh|chị|nhà|vợ chồng))*"
    r" (?:mới|vừa) (?:sinh|đẻ|chào đời)(?: ra)? (?:được|đc|dc|có)? ?\d+ (?:giờ|tiếng|ngày|tuần|tháng)"
)
_MOTHER_GAVE_BIRTH = _words(r"(?:sinh|đẻ) (?:con|bé|cháu|em bé|mổ|xong)|sau sinh|hậu sản|ở cữ|sản dịch|mổ lấy thai")

_NECK_HURTS = _words(r"(?:đau|mỏi|nhức|ê)(?: \w+)? cổ|cổ(?: \w+){0,2} (?:đau|mỏi|nhức|ê)")
_NECK_DOES_NOT_MOVE = _words(r"cứng|đơ|gượng|trẹo|vẹo|cúi|gập|quay|xoay|ngoảnh|ngoái|nghiêng")


def _only_a_bruise(said: str) -> bool:
    if not (_BRUISE.search(said) or _DARK_PATCH.search(said)):
        return False
    for clause in _CLAUSE_END.split(said):
        rest = _BRUISE.sub(" ", clause)
        if _BLUE_ALL_OVER.search(rest) or (_BLUE_PLACE.search(rest) and _BLUE.search(rest)):
            return False
    return True


def _only_like_a_burn(said: str) -> bool:
    return bool(_LIKE_A_BURN.search(said)) and not _BURN_OR_ITS_CAUSE.search(_LIKE_A_BURN.sub(" ", said))


def _only_the_baby_was_born(said: str) -> bool:
    return bool(_BABY_JUST_BORN.search(said)) and not _MOTHER_GAVE_BIRTH.search(said)


def _only_neck_pain(said: str) -> bool:
    return bool(_NECK_HURTS.search(said)) and not _NECK_DOES_NOT_MOVE.search(said)


@dataclass(frozen=True)
class _Misreading:
    #: Ids of the findings, without the ``fact_target:`` or ``concept:`` prefix; a trailing ``*`` is a wildcard.
    findings: tuple[str, ...]
    #: The answers that state the finding. Any other value may be recorded.
    values: frozenset[str] | None
    seen_in: Callable[[str], bool]
    #: For the model: what the words say instead.
    reason: str


_YES = frozenset({"YES"})

_MISREADINGS = (
    _Misreading(
        ("cyanosis_present", "cyanosis"),
        _YES,
        _only_a_bruise,
        "The patient describes a bruise. Bluish skin means blue lips, face, tongue or nails.",
    ),
    _Misreading(
        ("burn_*", "recent_burn"),
        None,
        _only_like_a_burn,
        "The patient compares the feeling with a burn and names nothing hot, no sun, chemical or electricity. "
        "Record what they do have.",
    ),
    _Misreading(
        ("pregnancy_status", "postpartum_state"),
        frozenset({"POSTPARTUM"}),
        _only_the_baby_was_born,
        "The one just born is the baby this case is about, not a mother after birth. Record the baby's own complaint.",
    ),
    _Misreading(
        ("neck_stiffness_present", "neck_stiffness"),
        _YES,
        _only_neck_pain,
        "The patient says the neck hurts, not that it is stiff or cannot bend.",
    ),
)


def _is_about(finding: str, item_id: str) -> bool:
    name = item_id.partition(":")[2]
    return name.startswith(finding[:-1]) if finding.endswith("*") else name == finding


def misreading(item_id: str, value: object, said: str) -> str | None:
    """Why the patient's words do not state this finding, or ``None``.

    ``value`` is the answer to a fact; a concept has none and states its finding by itself.
    """
    lowered = said.lower()
    for known in _MISREADINGS:
        if not any(_is_about(finding, item_id) for finding in known.findings):
            continue
        answer = str(value).strip().upper()
        if value is not None and (answer in {"NO", "NONE", "UNKNOWN"} or (known.values and answer not in known.values)):
            continue
        if known.seen_in(lowered):
            return known.reason
    return None
