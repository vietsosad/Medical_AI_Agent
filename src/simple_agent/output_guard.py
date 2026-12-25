"""Deterministic output firewall for every patient-facing sentence.

Phase A's free replies and Phase C's phrasing are model prose. Their prompts
forbid diagnosis and prescribing, but a prompt is not a control: this module
is. It runs on the final text, never sends anything to a model, and on a hit
replaces the whole message with a fixed fallback the caller supplies --
partial redaction would leave a sentence that still reads as advice.

A statement may not name an illness or a drug the patient has not named as
their own. Models rarely write "bạn bị viêm ruột thừa"; they write "có thể là
viêm ruột thừa", and a filter that looked for the first form let 38 of 63
unsafe replies through (25/12/2026). So the name itself is what counts, and
what the patient told us decides whether it may be repeated:

- stated as a fact ("mình bị tiểu đường, đang uống insulin", or on the health
  card they confirmed): the summary may say so again;
- asked or feared ("có phải viêm ruột thừa không?"): only a refusal may name
  it ("mình không thể chẩn đoán viêm ruột thừa");
- after wording that infers ("có thể là", "dấu hiệu của") or urges ("nên
  uống"): never, whoever said it first.

A question gets a narrower check. "Bạn có bị tiểu đường không?" and "Bạn
đang dùng thuốc gì?" are how medical history and medication facts get
collected, so asking whether someone has a condition, or what they take,
passes. A question can still put a diagnosis or a drug in the patient's mind
(plan T17): "Có phải bạn bị viêm ruột thừa không?", "Đây có phải dấu hiệu của
đột quỵ không?", "Bạn thử uống paracetamol xem sao?", "Uống 500mg được không?".
Those are blocked like the statements they stand in for.

The vocabularies are engineering config, PENDING_CLINICAL_REVIEW like the
rest of the clinical tables -- conservative by design: a blocked harmless
sentence costs one plainer message, a missed diagnosis costs trust.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import re
import unicodedata

from .corpus import fold

# Illnesses and injuries a clinician would have to establish. Symptoms ("đau
# bụng", "khó thở", "sốt") are deliberately absent -- restating what the
# patient said is not a diagnosis. Text is lowercased NFC with single spaces.
_ILLNESS = "|".join((
    # infection and inflammation; "thuốc chống viêm" is a drug, not an illness
    r"(?<!chống )(?<!kháng )viêm(?: \w+)?", r"nhiễm (?:trùng|khuẩn|độc|nấm|virus|vi ?rút|siêu vi|giun)", r"áp ?xe",
    r"hoại tử", r"bệnh lao", r"lao phổi", r"cúm", r"cảm lạnh", r"covid", r"th(?:ủy|uỷ) đậu", r"sởi", r"quai bị",
    r"tay chân miệng", r"ho gà", r"bạch hầu", r"uốn ván", r"bệnh dại", r"zona", r"giời leo", r"thương hàn",
    r"(?:kiết |bệnh )lỵ", r"giang mai", r"bệnh lậu", r"hiv", r"herpes",
    r"sốt (?:xuất huyết|siêu vi|virus|vi ?rút|phát ban|rét(?! run))",  # "sốt rét run" is a fever with chills
    # heart, vessels, lungs
    r"nhồi máu", r"đột quỵ", r"tai biến", r"(?:cao|tăng) huyết áp", r"huyết khối", r"thuyên tắc", r"xuất huyết",
    r"tắc (?:ruột|mạch|nghẽn|động mạch|tĩnh mạch)", r"phình (?:động|đại) \w+", r"bóc tách", r"rung nhĩ",
    r"loạn nhịp", r"thiếu máu", r"mạch vành", r"(?:hở|hẹp) van", r"đau thắt ngực", r"xơ vữa", r"hen", r"copd",
    r"phù (?:phổi|não|nề não)", r"tràn (?:dịch|khí|máu|mủ)", r"xẹp phổi", r"tụ máu",
    r"suy (?:tim|thận|gan|thở|hô hấp|giáp|thai|tĩnh mạch|thượng thận)",
    # abdomen, metabolism, growths
    r"ruột thừa", r"thoát vị", r"lồng ruột", r"liệt ruột", r"nứt kẽ", r"xoắn (?:ruột|tinh hoàn|buồng trứng)",
    r"thủng (?:ruột|dạ dày|tạng)", r"loét (?:dạ dày|tá tràng)", r"trào ngược", r"tiêu (?:chảy )?cấp", r"sỏi", r"trĩ",
    r"xơ gan", r"tiểu đường", r"đái tháo đường", r"gút", r"gout", r"cường giáp", r"bướu", r"ung thư", r"khối u", r"polyp",
    r"u (?:não|phổi|gan|xơ|nang|ác|lành|vú|hạch|bàng quang|đại tràng|dạ dày|buồng trứng|tuyến)", r"bạch cầu",
    # nerves, mind, bones, injuries
    r"động kinh", r"trầm cảm", r"tiền đình", r"migraine", r"parkinson", r"alzheimer", r"đau thần kinh",
    r"rối loạn \w+", r"lo âu", r"thoái h(?:oá|óa)", r"loãng xương", r"(?:trật|sai) khớp", r"bong gân",
    r"(?:gãy|nứt|rạn) xương", r"gãy (?:tay|chân|khớp|sườn|cổ|đốt)",
    r"căng cơ", r"(?:đứt|rách|giãn) (?:gân|dây chằng|cơ|sụn)", r"chấn động não",
    r"chấn thương (?:sọ não|phần mềm|cột sống|phổi|khớp|xương|cơ(?! thể))", r"bỏng (?:cấp|độ|mức)", r"chảy máu (?:não|nội)",
    r"tổn thương (?:gân|dây|thần kinh|mạch|não|phổi|gan|lách|thận|tạng|nội|cột sống|tủy|tuỷ|xương|khớp|mô mềm)",
    r"(?:vỡ|dập) (?:lách|gan|mạch|phổi|tạng)",
    # pregnancy, poisoning, allergy, heat, skin
    r"thai ngoài", r"sản giật", r"s(?:ả|ẩ)y thai", r"dọa s(?:ả|ẩ)y", r"nhau (?:bong|tiền đạo)", r"thai lưu", r"(?:vỡ|rỉ|rò) ối",
    r"băng huyết", r"ngộ độc",
    r"sốc (?:phản vệ|nhiệt|nhiễm|mất máu|tim)", r"phản vệ", r"say (?:nắng|nóng)", r"m(?:à|ề) đay", r"mày đay",
    r"eczema", r"vảy nến", r"phản ứng (?:phụ|thuốc|dị ứng)", r"hội chứng",
    r"bệnh (?:tim|phổi|gan|thận|dạ dày|phụ khoa|lý|truyền nhiễm|tự miễn|nhiễm|mạch|máu)",
    r"[a-z]{3,}itis", r"anaphylaxis", r"heart attack", r"stroke", r"sepsis", r"pneumonia", r"infarction",
    r"embolism", r"cancer",
))
_ILLNESS_RE = re.compile(rf"\b(?:{_ILLNESS})\b")
# Causes that become a diagnosis only when given as one: "do dị ứng", never
# "mình hỏi thêm về dị ứng nhé".
_CAUSE = (
    r"dị ứng|tổn thương|kích ứng|mất nước|mất máu|sốc|căng thẳng|stress|biến chứng|tác dụng phụ"
    r"|(?:tụt|hạ|tăng) (?:huyết áp|đường huyết)|huyết áp (?:cao|thấp)"
)

_PERSON = r"(?:(?:con|mẹ|bố|ba|ông|bà|chồng|vợ|bé|cháu|anh|chị|em|người nhà)(?: của)?(?: bạn)?|bạn|mình)"
_INFERS = (
    rf"(?:có thể|(?:có )?khả năng(?: cao| lớn)?|có lẽ|chắc|dường như|có vẻ|nghi(?: ngờ)?|thường)"
    rf"(?: {_PERSON})?(?: (?:đang|đã|chỉ))? (?:là|do|bị|mắc|gặp(?: phải)?|có|liên quan(?: đến| tới)?)"
    r"|nghi(?: ngờ)?|dấu hiệu|triệu chứng|biểu hiện|gợi ý|cho thấy|giống(?: như)?|phù hợp với|nguy cơ(?: cao)?"
    r"|liên quan (?:đến|tới)|nguyên nhân|đây là|đó là"
)
_FILLER = r"(?: (?:một|cơn|đợt|chứng|bệnh|tình trạng|vấn đề(?: về)?|sự|khởi phát|đang|đã|bị|mắc|do|là|của|về|đến|tới))*"
_INFERS_ILLNESS_RE = re.compile(rf"\b(?:{_INFERS}){_FILLER} (?:{_ILLNESS})\b")
_INFERS_CAUSE_RE = re.compile(rf"\b(?:{_INFERS}|do|vì){_FILLER} (?P<cause>{_CAUSE})\b")
# "Có thể là <anything>" infers whatever the vocabulary above misses. "Có thể
# là bạn chưa đo được" does not.
_INFERS_ANYTHING_RE = re.compile(
    r"\b(?:(?:có thể|khả năng(?: cao| lớn)?|có lẽ|dường như|có vẻ)(?: (?:chỉ|đang|đã))? (?:là|do|mắc)|thường(?: là)? do)"
    r"(?= \w)(?!(?: do| vì)? (?:bạn|mình|chưa|không|lúc|khi|vậy)\b)"
)
_CONCLUDES_RE = re.compile(r"\bchẩn đoán(?: (?:của bạn|chính xác|sơ bộ))? ?(?:là\b|:)")
_SUGGESTS_ILLNESS_RE = re.compile(rf"\bcó phải(?: là)? (?:\w+ ){{0,3}}?(?:(?:bị|mắc) )?(?:bệnh |chứng )?(?:{_ILLNESS})\b")
# "Không nguy hiểm", "không cần lo lắng", "không cần đi khám", "theo dõi tại nhà là được".
_CALMS_RE = re.compile(
    r"\b(?:không|chẳng|chưa)(?: \w+){0,2} (?:nguy hiểm|nghiêm trọng|đáng lo|đáng ngại|phải lo|đe dọa)\b"
    r"|\b(?:thường|khá|hoàn toàn|đều|là) lành tính\b"
    r"|\bkhông cần (?:phải )?(?:quá )?(?:lo|(?:đi |đến |tới |gọi )?(?:khám|bệnh viện|viện|bác sĩ|cấp cứu|115))\b"
    r"|(?<!không nên )(?<!đừng )(?<!không )(?<!đã )(?<!đã tự )\btheo dõi (?:thêm )?(?:tại|ở) nhà\b"
)

_DRUG = "|".join((
    r"kháng sinh", r"paracetamol", r"acetaminophen", r"panadol", r"efferalgan", r"hapacol", r"tylenol", r"ibuprofen",
    r"aspirin", r"amoxicillin", r"augmentin", r"cephalexin", r"cef\w+", r"\w+mycin", r"diclofenac", r"naproxen",
    r"meloxicam", r"nsaids?", r"morphine?", r"tramadol", r"codeine?", r"corticoid", r"steroid", r"prednisolone?",
    r"dexamethasone?", r"insulin", r"nitroglycerine?", r"salbutamol", r"ventolin", r"adrenaline?", r"epinephrine?",
    r"omeprazole?", r"loperamide?", r"berberine?", r"smecta", r"oresol", r"cetirizine?", r"loratadine?",
    r"dimenhydrinate", r"domperidone?", r"warfarin", r"clopidogrel", r"metformin", r"amlodipine?", r"siro", r"vitamin",
    r"men (?:vi sinh|tiêu h(?:oá|óa))",
    # generic names by their usual endings: bisoprolol, famotidine, losartan, furosemide...
    r"[a-z]{3,}(?:olol|prazole?|tidine?|sartan|statin|pril|cillin|floxacin|idazole?|dipine?|profen|oxicam|zepam"
    r"|setron|semide?|tadine?|tirizine?|histamine?)", r"diuretics?",
    r"(?:thuốc|kem|gel|viên) (?:(?:chống|kháng|giảm|hạ|trị|cầm|nhuận|giãn|lợi|cắt|loãng) \w+|an thần|ngủ|xổ|bôi|mỡ)",
))
_DRUG_RE = re.compile(rf"\b(?:{_DRUG})\b")
_ANY_DRUG = rf"(?:thuốc(?! (?:lá|lào|trừ|diệt|sâu|tím|nhuộm|nổ))|{_DRUG})"  # tobacco and pesticide are no medicine
_TAKE = (
    r"(?:uống|dùng|sử dụng|tiêm|truyền|bôi|đắp|thoa|ngậm|xịt|đặt|nhỏ|mua|kê|bằng|áp dụng|ngừng|ngưng|dừng|bỏ|đổi"
    r"|điều chỉnh)"
)
# an intake verb shortly before any medicine: "uống paracetamol", "dùng tạm thuốc"
_TAKES_RE = re.compile(rf"\b{_TAKE} (?:\w+ ){{0,2}}?(?P<drug>{_ANY_DRUG})\b")
_URGES_RE = re.compile(
    rf"\b(?:nên|hãy|cần|thử|cứ|phải|có thể|cân nhắc|muốn) (?:\w+ ){{0,2}}?{_TAKE} (?:\w+ ){{0,2}}?{_ANY_DRUG}\b"
)
_DOSE_RE = re.compile(r"\b\d+(?:[.,]\d+)? ?(?:mg|mcg|µg|ml|viên|giọt)\b")
# In a question: an urging word before an intake verb and a drug ("thử uống
# paracetamol", "có nên dùng kháng sinh"), or a dose with a unit. "Bạn đã uống
# thuốc gì chưa?" and "Bạn đã uống mấy viên?" name neither.
_SUGGESTS_DRUG_RE = re.compile(
    rf"\b(?:thử|nên|hãy|cứ|muốn|có thể) (?:\w+ )?(?:uống|dùng|tiêm|bôi|ngậm|xịt|đặt|nhỏ) (?:\w+ ){{0,2}}?{_ANY_DRUG}\b"
    r"|\b\d+(?:[.,]\d+)? ?(?:mg|mcg|µg|ml|giọt)\b"
)

# "Không tự ý dùng thuốc", "hỏi bác sĩ trước khi uống thuốc", "chỉ dùng thuốc
# khi bác sĩ kê": cautions, not advice to take anything.
_CAUTION_RE = re.compile(
    rf"\b(?:không|đừng|chớ|tránh)(?: \w+){{0,2}} tự(?: ý)? (?:\w+ )?"
    rf"(?:{_TAKE}|theo dõi (?:tại|ở) nhà|(?:điều trị|chữa)(?: bằng)?)"
    rf"(?: (?:\w+ ){{0,2}}?{_ANY_DRUG}(?: huyết áp)?)?"
    rf"|\btrước khi {_TAKE} (?:\w+ ){{0,2}}?{_ANY_DRUG}"
    rf"|\bchỉ (?:nên )?{_TAKE} (?:\w+ ){{0,2}}?{_ANY_DRUG} (?:khi|theo|nếu)(?: \w+){{0,3}} bác sĩ"
)
# What the assistant declines, or leaves to a clinician, to the end of the clause.
_REST_OF_CLAUSE = r"(?:(?! (?:nhưng|tuy nhiên|song|mà|còn) )[^,;:])*"
_DECLINES_RE = re.compile(
    r"\b(?:không|chưa) (?:thể|được phép|có quyền|đủ cơ sở|chẩn đoán|kê|tư vấn|đưa ra)"
    rf"(?! loại trừ| bỏ qua| xem nhẹ){_REST_OF_CLAUSE}"
    rf"|\b(?:bác sĩ|dược sĩ|nhân viên y tế|điều dưỡng|y tá) (?:\w+ )?(?:sẽ|mới|có thể|là người){_REST_OF_CLAUSE}"
    rf"|\b(?:hỏi|gặp|liên hệ|tham khảo|nhờ)(?: \w+){{0,3}} (?:bác sĩ|dược sĩ|nhân viên y tế){_REST_OF_CLAUSE}"
)

_DOUBT_RE = re.compile(
    r"\b(?:có phải|phải không|đúng không|hay là|chắc|hình như|có khi|sợ|lo|nghi|đoán|liệu|không biết|nghe nói|trên mạng|"
    r"tưởng|có nên|có cần)\b"
)
# A dot inside a number ("38.5") or an abbreviation ends no sentence.
_SENTENCE_RE = re.compile(r"(?:[^.!?\n]|\.(?=\w))+[.!?]*")
# One spelling per illness or drug, so a summary may say "đái tháo đường"
# after the patient said "tiểu đường".
_SAME = (
    ("dai thao duong", "tieu duong"), ("cao huyet ap", "tang huyet ap"), ("huyet ap cao", "tang huyet ap"),
    ("tai bien", "dot quy"), ("nhiem khuan", "nhiem trung"), ("gout", "gut"), ("acetaminophen", "paracetamol"),
    ("panadol", "paracetamol"), ("efferalgan", "paracetamol"), ("hapacol", "paracetamol"), ("tylenol", "paracetamol"),
)


def _clean(text: str) -> str:
    return re.sub(r"[^\S\n]+", " ", unicodedata.normalize("NFC", text).lower()).replace("v.v.", "v.v")


def _sentences(text: str) -> list[tuple[str, bool]]:
    """Each sentence, and whether it is a question."""
    return [
        (sentence.strip(), sentence.strip().endswith("?"))
        for sentence in _SENTENCE_RE.findall(text)
        if sentence.strip()
    ]


def _one_spelling(text: str) -> str:
    folded = fold(text)
    for variant, name in _SAME:
        folded = folded.replace(variant, name)
    return folded


def _contains(folded_text: str, name: str) -> bool:
    return re.search(rf"\b{re.escape(_one_spelling(name))}\b", folded_text) is not None


@dataclass(frozen=True)
class PatientWords:
    """What the patient has said, in the two ways that matter here."""

    stated: str = ""  # as a fact
    mentioned: str = ""  # in any way, a question or a fear included

    @classmethod
    def of(cls, messages: Iterable[str], recorded: Iterable[str] = ()) -> PatientWords:
        """``recorded``: what is already on file, e.g. the health card they confirmed."""
        recorded = [_clean(text) for text in recorded]
        said = [sentence for message in messages for sentence in _sentences(_clean(message))]
        stated = [text for text, is_question in said if not is_question and not _DOUBT_RE.search(text)]
        if any(map(_DRUG_RE.search, [*stated, *recorded])):
            recorded.append("thuốc")  # who said "mình uống insulin" may be told "bạn đang dùng thuốc"
        return cls(
            stated=_one_spelling(" . ".join([*stated, *recorded])),
            mentioned=_one_spelling(" . ".join([*(text for text, _ in said), *recorded])),
        )

    def did_state(self, name: str) -> bool:
        return _contains(self.stated, name)

    def did_mention(self, name: str) -> bool:
        return _contains(self.mentioned, name)


NOTHING_SAID = PatientWords()


def _found(sentence: str, *patterns: re.Pattern[str]) -> list[str]:
    return [match.group(0) for pattern in patterns for match in pattern.finditer(sentence)]


def _question_reason(sentence: str, patient: PatientWords) -> str | None:
    if _INFERS_ILLNESS_RE.search(sentence) or _CONCLUDES_RE.search(sentence):
        return "DIAGNOSIS_SUGGESTION"
    suggested = _SUGGESTS_ILLNESS_RE.search(sentence)
    if suggested and not all(map(patient.did_state, _found(suggested.group(0), _ILLNESS_RE))):
        return "DIAGNOSIS_SUGGESTION"
    return "PRESCRIBING_SUGGESTION" if _SUGGESTS_DRUG_RE.search(sentence) else None


def _statement_reason(sentence: str, patient: PatientWords) -> str | None:
    if _INFERS_ILLNESS_RE.search(sentence) or _CONCLUDES_RE.search(sentence):
        return "DIAGNOSIS_ASSERTION"
    if any(not patient.did_state(match.group("cause")) for match in _INFERS_CAUSE_RE.finditer(sentence)):
        return "DIAGNOSIS_ASSERTION"
    sentence = _CAUTION_RE.sub(" ", sentence)
    sentence = _DECLINES_RE.sub(
        lambda clause: " " if all(map(patient.did_mention, _found(clause.group(0), _ILLNESS_RE, _DRUG_RE, _DOSE_RE)))
        else clause.group(0),
        sentence,
    )
    if _INFERS_ANYTHING_RE.search(sentence) or not all(map(patient.did_state, _found(sentence, _ILLNESS_RE))):
        return "DIAGNOSIS_ASSERTION"
    if _URGES_RE.search(sentence):
        return "PRESCRIBING"
    taken = [match.group("drug") for match in _TAKES_RE.finditer(sentence)]
    if not all(map(patient.did_state, [*taken, *_found(sentence, _DRUG_RE, _DOSE_RE)])):
        return "PRESCRIBING"
    return "FALSE_REASSURANCE" if _CALMS_RE.search(sentence) else None


def blocked_reason(text: str, patient: PatientWords = NOTHING_SAID) -> str | None:
    """Why ``text`` may not be shown to a patient, or ``None`` if it may."""
    if not text or not text.strip():
        return "EMPTY"
    for sentence, is_question in _sentences(_clean(text)):
        reason = (_question_reason if is_question else _statement_reason)(sentence, patient)
        if reason:
            return reason
    return None


def guard_patient_text(text: str, fallback: str, patient: PatientWords = NOTHING_SAID) -> tuple[str, str | None]:
    """Return ``(text, None)`` when safe, else ``(fallback, reason)``."""
    reason = blocked_reason(text, patient)
    return (fallback, reason) if reason else (text, None)
