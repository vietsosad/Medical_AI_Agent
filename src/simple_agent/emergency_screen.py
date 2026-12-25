"""Deterministic emergency screen, run on the raw patient message before any LLM.

Without it the live path only noticed "con tôi ngất xỉu" or "nôn ra máu" if
Phase A happened to extract the right fact -- and noticed nothing at all
while OpenAI was down, because then no turn ran.

What a hit does, and does not do (ADR-0002, 17/12/2026, which replaces the
27/10/2026 decision to keep the interview going):
- it DOES answer at once with a fixed, conditional "call 115" instruction --
  no model call, so a slow or failed model cannot delay it -- and flag the
  case so it reaches the nurse queue ahead of everything else;
- it DOES hold the AI interview for that case: no further model questions,
  which could keep a patient typing instead of calling. The patient can still
  write; each message is screened, recorded for staff and acknowledged with a
  fixed reply;
- it does NOT assign an ESI or lock the chat. A phrase is a reason for a
  human to look now, not a triage level -- the engineering contract forbids
  ``keyword -> ESI``.

Matching is built to stay quiet on look-alikes: accented patterns run on the
text as typed; folded (diacritic-free) patterns run too, for patients who type
without accents, with explicit exclusions where folding collides ("ngạt mũi"
vs "ngất", "một xíu" vs "xỉu", "từ từ" vs "tự tử", "đã tìm" vs "da tím").
Denied mentions, questions about a term, and events placed long ago are
skipped. The vocabulary is engineering config, PENDING_CLINICAL_REVIEW.

Scope is decided per clause, never per message (plan P0-01, 17/12/2026). A
whole message used to go quiet as soon as any part of it asked about a term,
so "Tôi đang khó thở dữ dội. Chỉ số SpO2 là gì?" raised nothing, and one
"năm ngoái" anywhere silenced a current event in another sentence. Now:

- a question about a term masks only its own span -- from a marker such as
  "dấu hiệu của" to the end of the clause, or the whole clause before "là gì"
  -- unless the masked part itself reports something happening now;
- a clause is history when it, or an earlier clause of its sentence, is placed
  long ago and nothing in it is placed now; "lúc đó" carries the time of the
  sentence before. A new sentence starts with no time of its own;
- the rules then run on the whole message with only those spans blanked, so a
  pattern that legitimately spans clauses ("đau ngực, lan ra tay") still
  matches. Self-harm is never discounted as history.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from functools import lru_cache

from src.agents.guardrails import screen_red_flag_candidate

from .corpus import fold
from .everyday_signs import EVERYDAY_SIGNS, told_as_harmless


@dataclass(frozen=True)
class EmergencySignal:
    rule_id: str
    kind: str  # "EMERGENCY" | "SELF_HARM"
    label: str  # Vietnamese description, shown to patient and nurse
    trigger: str  # the matched text, as screened

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class _Rule:
    rule_id: str
    kind: str
    label: str
    accented: str
    folded: str | None = None  # explicit override where fold(accented) collides
    # Wide patterns ("ngực ... lan ... tay", "môi ... tím") can swallow a denial
    # inside the match itself ("đau ngực nhưng không lan ra tay", "môi không
    # tím"); such rules reject a match that contains a negator word.
    span_negation: bool = False


_RULES = (
    _Rule(
        "SA_SCREEN_SYNCOPE_V1", "EMERGENCY", "ngất hoặc bất tỉnh",
        r"(?<!thơm )ngất(?! mũi)|(?<!một )(?<!chút )(?<!tí )xỉu|bất tỉnh|lịm đi|mất ý thức"
        r"|(?:gọi|lay) (?:mãi )?không tỉnh|không tỉnh lại",
    ),
    _Rule(
        "SA_SCREEN_SEIZURE_V1", "EMERGENCY", "co giật",
        r"co giật|lên cơn giật|lên cơn động kinh|sùi bọt mép|giật toàn thân",
    ),
    _Rule(
        "SA_SCREEN_BLEEDING_GI_V1", "EMERGENCY", "nôn hoặc ho ra máu",
        r"(?:nôn|ói|mửa) (?:ra )?(?:rất )?(?:nhiều )?máu|thổ huyết|ho ra (?:rất )?(?:nhiều )?máu"
        r"|đi (?:ngoài|cầu) ra (?:rất )?nhiều máu|phân đen như bã cà phê",
    ),
    _Rule(
        "SA_SCREEN_HEAVY_BLEEDING_V1", "EMERGENCY", "chảy máu nhiều",
        r"chảy (?:rất )?nhiều máu|chảy máu (?:rất )?nhiều|máu chảy (?:rất )?nhiều"
        r"|chảy máu không (?:cầm|ngừng|dừng)|máu (?:chảy )?không (?:cầm|ngừng|dừng)|mất nhiều máu"
        r"|máu phun|băng huyết",
    ),
    _Rule(
        "SA_SCREEN_CHEST_PAIN_V1", "EMERGENCY", "đau ngực lan ra tay, vai, hàm hoặc kèm vã mồ hôi",
        r"đau (?:tức |thắt |bóp |nhói )?ngực[^.?!]{0,40}(?:lan|lên|xuống|sang|ra)[^.?!]{0,15}"
        r"(?:tay|vai|hàm|cằm|lưng)|đau (?:tức |thắt |bóp )?ngực[^.?!]{0,40}vã mồ hôi",
        span_negation=True,  # "đau ngực nhưng không lan ra tay"
    ),
    _Rule(
        "SA_SCREEN_CYANOSIS_V1", "EMERGENCY", "tím tái",
        r"tím tái|tái tím|tím ngắt|môi (?:bị )?tím|tím môi",
        folded=r"tim tai|tai tim|tim ngat|moi (?:bi )?tim(?! (?:hieu|thay|ra|kiem|duoc|cach|vien|nha))|tim moi",
    ),
    _Rule(
        "SA_SCREEN_RESPIRATORY_V1", "EMERGENCY", "khó thở nặng",
        r"ngạt thở|thở hổn hển|thở không ra hơi|không thở (?:được|nổi)|thở rít"
        r"|khó thở (?:dữ dội|nặng|không nói được|không nằm được)|không nói (?:được|hết) (?:thành )?câu",
    ),
    _Rule(
        "SA_SCREEN_STROKE_V1", "EMERGENCY", "dấu hiệu đột quỵ (méo miệng, yếu hoặc tê nửa người)",
        r"méo miệng|liệt nửa người|yếu nửa người|tê nửa người|mặt (?:bị )?lệch"
        r"|(?:đột ngột )?nói ngọng đột ngột|đột ngột nói ngọng",
    ),
    _Rule(
        "SA_SCREEN_ANAPHYLAXIS_V1", "EMERGENCY", "sưng môi, lưỡi hoặc họng kèm khó thở",
        r"sưng (?:môi|lưỡi|họng|mặt)[^.?!]{0,30}khó thở|khó thở[^.?!]{0,30}sưng (?:môi|lưỡi|họng|mặt)"
        r"|sốc phản vệ",
        span_negation=True,  # "sưng môi nhưng không khó thở"
    ),
    _Rule(
        "SA_SCREEN_SELF_HARM_V1", "SELF_HARM", "ý định tự làm hại bản thân",
        r"tự tử|tự sát|không muốn sống nữa|tự làm hại (?:bản thân|mình)|kết thúc cuộc (?:đời|sống)",
        # "tu tu" is also "từ từ" (slowly) once accents are gone.
        folded=r"tu sat|khong muon song nua|tu lam hai (?:ban than|minh)|ket thuc cuoc (?:doi|song)",
    ),
    # V2 (06/11/2026): phrasings the V1 vocabulary missed on the generated_mock_v2
    # train/validation/review openings. Each one is a CURRENT-emergency wording,
    # not a bare symptom word; wide ones reject a denial inside the match.
    _Rule(
        # Indirect wording: wishing not to wake up, "no longer having to live",
        # hurting oneself "to be done with it". A missed self-harm signal costs
        # more than an unnecessary check-in, but hyperbole ("đau muốn chết")
        # stays out.
        "SA_SCREEN_SELF_HARM_V2", "SELF_HARM", "ý nghĩ tự làm hại bản thân",
        r"ngủ(?: một giấc)?(?: rồi)? không (?:bao giờ )?(?:dậy|tỉnh) (?:nữa|lại)"
        r"|không (?:phải|thiết) sống (?:nữa|tiếp)|chán sống|không thiết sống"
        r"|(?:chết|biến mất) (?:đi )?cho (?:xong|rồi|nhẹ nợ|khuất mắt)"
        r"|(?:tự )?làm đau (?:bản thân|mình) cho (?:xong|rồi)|tự làm đau (?:bản thân|mình)"
        r"|kết thúc mọi (?:chuyện|thứ)",
    ),
    _Rule(
        "SA_SCREEN_SYNCOPE_V2", "EMERGENCY", "bất tỉnh, gọi không đáp",
        r"nằm bất động[^.?!]{0,25}(?:gọi|lay|hỏi)(?: \S+)? không (?:trả lời|thưa|đáp|tỉnh|dậy)",
    ),
    _Rule(
        "SA_SCREEN_BLEEDING_GI_V2", "EMERGENCY", "nôn ra máu hoặc đi ngoài ra máu nhiều",
        r"(?:nôn|ói|mửa)[^.?!]{0,40}bã cà phê"
        r"|(?:nôn|ói|mửa) ra (?:cả |một |nửa )?(?:vũng|bãi|bát|chén|cốc|ca|chậu) máu"
        r"|máu[^.?!]{0,30}(?:nửa|cả|một) (?:cốc|bát|chén|chậu|vũng)"
        r"|đi (?:ngoài|cầu|tiêu) ra toàn máu"
        r"|(?:máu|đỏ)(?: \S+){0,2} cả bồn cầu"
        r"|phân đen (?:sệt )?(?:như )?(?:hắc ín|nhựa đường|bã cà phê)",
        span_negation=True,
    ),
    _Rule(
        "SA_SCREEN_HEAVY_BLEEDING_V2", "EMERGENCY", "chảy máu nhiều",
        r"máu[^.?!]{0,15}ồ ạt|ồ ạt[^.?!]{0,10}máu"
        r"|ướt sũng[^.?!]{0,25}(?:băng|khăn|gạc)|(?:băng|khăn|gạc)[^.?!]{0,15}ướt sũng"
        r"|chảy máu (?:ko|k|hông|chẳng) (?:cầm|ngừng|dừng)|máu (?:chảy )?(?:ko|k|hông) (?:cầm|ngừng|dừng)",
    ),
    _Rule(
        # "thắt/nặng/đè ngực" spreading to the arms, jaw or back -- V1 only knew
        # "đau ... ngực" and a short window to the limb.
        "SA_SCREEN_CHEST_PAIN_V2", "EMERGENCY", "đau, thắt hoặc nặng ngực lan ra tay, vai, hàm, lưng hoặc kèm vã mồ hôi",
        r"(?:đau|tức|thắt|nặng|bóp|đè|nhói)[^.?!]{0,12}ngực[^.?!]{0,40}(?:lan|lên|xuống|sang|ra)[^.?!]{0,25}"
        r"(?:tay|vai|hàm|cằm|lưng)"
        r"|ngực[^.?!]{0,25}(?:thắt|bóp|đè|nặng|tức|đau)[^.?!]{0,30}(?:lan|lên|xuống|sang|ra)[^.?!]{0,25}"
        r"(?:tay|vai|hàm|cằm|lưng)"
        r"|(?:tức|thắt|nặng|bóp|đè)[^.?!]{0,12}ngực[^.?!]{0,40}vã mồ hôi",
        span_negation=True,
    ),
    _Rule(
        "SA_SCREEN_RESPIRATORY_V2", "EMERGENCY", "khó thở nặng",
        r"nói (?:được )?(?:vài|mấy|dăm|một hai) (?:chữ|tiếng|từ|câu)[^.?!]{0,25}(?:ngừng|dừng|nghỉ)"
        r"|nói không (?:hết|thành|nổi|ra) (?:được )?câu"
        r"|(?:ngồi|nằm) (?:yên|im|nghỉ)(?: \S+){0,2} (?:khó thở|thở không nổi|hụt hơi|thở mệt)",
        span_negation=True,
    ),
    _Rule(
        "SA_SCREEN_STROKE_V2", "EMERGENCY", "dấu hiệu đột quỵ (méo miệng, yếu hoặc tê nửa người)",
        r"(?:miệng|mặt|mép)(?: \S+){0,3} (?:xệ|méo|lệch|trễ)(?: \S+){0,3} (?:một|1) bên"
        r"|(?:xệ|méo|lệch) (?:hẳn )?(?:sang )?(?:một|1) bên"
        r"|(?:đột ngột|tự nhiên|bỗng nhiên|bỗng)[^.?!]{0,40}nói (?:lộn xộn|lẫn lộn|ngọng|lắp|đớ)"
        r"|ấp úng không thành câu",
        span_negation=True,
    ),
    _Rule(
        # A limb that turns cold or white and numb, often then cannot be moved:
        # an acute arterial occlusion. V1 only "caught" it by folding "lạnh
        # ngắt" into "ngất".
        "SA_SCREEN_LIMB_ISCHEMIA_V2", "EMERGENCY", "tay hoặc chân lạnh ngắt, trắng bệch kèm tê",
        r"(?:lạnh ngắt|lạnh toát|trắng bệch|tái nhợt)[^.?!]{0,30}tê (?:bì|cứng|rần|dại)",
        span_negation=True,
    ),
    _Rule(
        "SA_SCREEN_CYANOSIS_V2", "EMERGENCY", "tím tái",
        r"môi(?: \S+){0,2} tím",
        folded=r"moi(?: \S+){0,2} tim(?! (?:hieu|thay|ra|kiem|duoc|cach|vien|nha))",
        span_negation=True,
    ),
)

_ACCENTED_NEGATORS = frozenset({"không", "chưa", "chẳng", "chả", "ko", "hông"})
# Folded "cha"/"chang" are also "cha" (father) and "chàng": left out on purpose.
_FOLDED_NEGATORS = frozenset({"khong", "chua", "ko", "hong"})
_NEGATION_WINDOW = 3
# "Không thấy đau ngực hay ngất": a denial runs on through a list.
_LIST_JOINERS = frozenset({"hay", "hoặc", "lẫn", "hoac", "lan"})

# A question about a term, by where the term sits: after "dấu hiệu của", before "là gì".
_ABOUT_WHAT_FOLLOWS = (
    "giải thích", "tìm hiểu", "dấu hiệu của", "triệu chứng của", "làm sao biết", "phòng tránh", "phòng ngừa",
    "tại sao người ta", "sao người ta", "người ta hay nói", "người ta hay bảo", "hỏi kiến thức", "chút kiến thức",
)
_ABOUT_WHAT_PRECEDES = (
    "nghĩa là gì", "có nghĩa gì", "là gì", "biểu hiện như thế nào", "biểu hiện thế nào", "biểu hiện ra sao",
)
_LONG_AGO = (
    "năm ngoái", "năm trước", "mấy năm", "hồi nhỏ", "từ nhỏ", "ngày xưa", "tiền sử",
    "hồi trước", "trước đây", "đã từng", "từng bị", "hồi bé", "hồi xưa", "hồi trẻ", "có lần", "cách đây mấy tháng",
    "năm xưa",
)
_RECENT = (
    "vừa", "lúc nãy", "hồi nãy", "ban nãy", "hôm nay", "đang", "bây giờ", "mới", "sáng nay",
    "trưa nay", "chiều nay", "tối nay", "đêm nay", "giờ",
)
# Points back at a time already named ("năm ngoái tôi ngất. Lúc đó ...").
_SAME_TIME_AS_BEFORE = ("lúc đó", "khi đó", "hồi đó", "lần đó", "lúc ấy", "khi ấy", "hồi ấy", "lần ấy")
_SENTENCE_BREAK = re.compile(r"[.!?\n](?!\d)")  # decimal points are not breaks: "37.8"
# Nor decimal commas: "38,6". "Nhưng" opens a clause of its own: "từng bị co
# giật hồi nhỏ nhưng giờ khỏe" places nothing now but the second half.
_CLAUSE_BREAK = re.compile(r"[;:]|,(?!\d)|(?<!\w)(?:nhưng|nhung)(?!\w)")
_NOW, _PAST, _SAME_AS_BEFORE = "NOW", "PAST", "SAME_AS_BEFORE"


def _lower(text: str) -> str:
    """NFC, lowercase, single spaces -- a line break is kept as a sentence break."""
    text = re.sub(r"[^\S\n]+", " ", unicodedata.normalize("NFC", text).lower())
    return re.sub(r" ?\n\s*", "\n", text).strip()


@lru_cache(maxsize=4096)
def _fold_char(char: str) -> str:
    folded = fold(char)
    return folded if len(folded) == 1 else char


class _FoldTable(dict[int, str]):
    """``str.translate`` table for ``_fold_char``, filled in as characters turn up."""

    def __missing__(self, code: int) -> str:
        folded = _fold_char(chr(code))
        if len(self) < 4096:  # a message may hold any of a million characters
            self[code] = folded
        return folded


_FOLD_TABLE = _FoldTable()


def _fold_aligned(text: str) -> str:
    """``fold`` one character at a time: offsets line up with ``text``.

    ``fold`` itself collapses whitespace, which would misalign a text whose
    masked spans were blanked with spaces.
    """
    return text.translate(_FOLD_TABLE)


def _marker_patterns(markers: tuple[str, ...]) -> tuple[tuple[re.Pattern[str], re.Pattern[str]], ...]:
    return tuple(
        (re.compile(rf"(?<!\w){re.escape(marker)}(?!\w)"), re.compile(rf"(?<!\w){re.escape(fold(marker))}(?!\w)"))
        for marker in markers
    )


def _any_marker(*groups: tuple[str, ...]) -> re.Pattern[str]:
    """One pattern for every marker in ``groups``, to be read on the folded text.

    An accented marker folds to its folded form at the same offsets, so a
    folded text without a match has no marker in it, however it was typed.
    """
    return re.compile(rf"(?<!\w)(?:{'|'.join(re.escape(fold(marker)) for group in groups for marker in group)})(?!\w)")


_FOLLOWS_RE = _marker_patterns(_ABOUT_WHAT_FOLLOWS)
_PRECEDES_RE = _marker_patterns(_ABOUT_WHAT_PRECEDES)
_LONG_AGO_RE = _marker_patterns(_LONG_AGO)
_SAME_TIME_RE = _marker_patterns(_SAME_TIME_AS_BEFORE)
_ANY_ABOUT_RE = _any_marker(_ABOUT_WHAT_FOLLOWS, _ABOUT_WHAT_PRECEDES)
_ANY_LONG_AGO_RE = _any_marker(_LONG_AGO)
_ANY_RECENT_RE = _any_marker(_RECENT)


def _placed_now(folded: str, start: int, end: int) -> bool:
    """Whether ``[start, end)`` says "now", typed with accents or not.

    These markers can only keep the screen firing, so a look-alike counts too:
    an ambiguous word errs toward an alarm.
    """
    return _ANY_RECENT_RE.search(folded, start, end) is not None


def _find_marker(
    patterns: tuple[tuple[re.Pattern[str], re.Pattern[str]], ...],
    accented: str,
    folded: str,
    start: int,
    end: int,
) -> tuple[int, int] | None:
    """Earliest marker in ``[start, end)``, as typed or typed without accents.

    Every marker looked up here can only silence the screen, so a folded match
    counts only where the patient really typed without accents ("lạ gì" is not
    "là gì"). The "now" markers are read by ``_placed_now`` instead.
    """
    best: tuple[int, int] | None = None
    for accented_re, folded_re in patterns:
        for text, pattern, is_folded in ((accented, accented_re, False), (folded, folded_re, True)):
            match = pattern.search(text, start, end)
            if match is None:
                continue
            if is_folded and accented[match.start():match.end()] != match.group(0):
                continue
            if best is None or match.start() < best[0]:
                best = (match.start(), match.end())
    return best


def _clauses(text: str) -> Iterator[list[tuple[int, int]]]:
    """Each sentence of ``text`` as its clauses' ``(start, end)`` offsets."""
    sentence_start = 0
    for sentence_end in [match.start() for match in _SENTENCE_BREAK.finditer(text)] + [len(text)]:
        spans: list[tuple[int, int]] = []
        clause_start = sentence_start
        for brk in _CLAUSE_BREAK.finditer(text, sentence_start, sentence_end):
            spans.append((clause_start, brk.start()))
            clause_start = brk.end()
        spans.append((clause_start, sentence_end))
        yield spans
        sentence_start = sentence_end + 1


def _question_start(accented: str, folded: str, start: int, end: int) -> int | None:
    """Where a clause starts asking about a term instead of reporting, if it does."""
    cut: int | None = None
    follows = _find_marker(_FOLLOWS_RE, accented, folded, start, end)
    if follows and not _placed_now(folded, follows[1], end):
        cut = follows[0]  # "dấu hiệu của đột quỵ ..." -- unless "... con tôi đang ..." follows
    precedes = _find_marker(_PRECEDES_RE, accented, folded, start, end)
    if precedes:
        # "co giật là gì" asks about the whole clause; "con tôi đang co giật
        # nghĩa là gì" (no comma) still reports the part before the marker.
        question = precedes[0] if _placed_now(folded, start, precedes[0]) else start
        cut = question if cut is None else min(cut, question)
    return cut


def _clause_time(accented: str, folded: str, start: int, end: int) -> str | None:
    if _placed_now(folded, start, end):
        return _NOW
    if _find_marker(_LONG_AGO_RE, accented, folded, start, end):
        return _PAST
    if _find_marker(_SAME_TIME_RE, accented, folded, start, end):
        return _SAME_AS_BEFORE
    return None


def _scoped_views(accented: str) -> tuple[str, str]:
    """``accented`` with out-of-scope spans blanked: (for events, for self-harm).

    Spans are replaced by spaces of the same length, so every offset -- and the
    accented/folded alignment ``_match_rules`` relies on -- is preserved.
    """
    folded = _fold_aligned(accented)
    if not _ANY_ABOUT_RE.search(folded) and not _ANY_LONG_AGO_RE.search(folded):
        return accented, accented  # no question about a term, nothing placed long ago
    questions = list(accented)
    events = list(accented)
    time_before: str | None = None  # the last time any clause was placed at
    for sentence in _clauses(accented):
        sentence_time: str | None = None
        for start, end in sentence:
            cut = _question_start(accented, folded, start, end)
            if cut is not None:
                questions[cut:end] = events[cut:end] = " " * (end - cut)
            own = _clause_time(accented, folded, start, end)
            time = (time_before if own == _SAME_AS_BEFORE else own) or sentence_time
            if time is not None:
                sentence_time = time_before = time
            if time == _PAST:
                events[start:end] = " " * (end - start)
    return "".join(events), "".join(questions)


def _is_negated(text: str, start: int, negators: frozenset[str]) -> bool:
    # Only the words right before the match, and never across a clause break.
    words = re.split(r"[,;.!?]", text[:start])[-1].split()
    in_a_list = bool(words) and words[-1] in _LIST_JOINERS
    return any(word in negators for word in (words if in_a_list else words[-_NEGATION_WINDOW:]))


def _compile(pattern: str) -> re.Pattern[str]:
    # Matches start at a word boundary: without it "đổi màu" (colour change),
    # folded to "doi mau", contained "oi mau" and read as "ói máu".
    return re.compile(rf"(?<!\w)(?:{pattern})")


_COMPILED = tuple(
    (rule, _compile(rule.accented), _compile(rule.folded or fold(rule.accented)))
    for rule in _RULES
)
# Every rule of a kind as one pattern, accented and folded. Most messages match
# neither, which settles them in two scans instead of two per rule.
_ANY_RULE = {
    kind: (
        _compile("|".join(rule.accented for rule in _RULES if rule.kind == kind)),
        _compile("|".join(rule.folded or fold(rule.accented) for rule in _RULES if rule.kind == kind)),
    )
    for kind in ("EMERGENCY", "SELF_HARM")
}


_EVERYDAY = tuple(
    (sign, _compile(sign.pattern(folded=False)), _compile(sign.pattern(folded=True))) for sign in EVERYDAY_SIGNS
)
_ANY_EVERYDAY = {
    kind: tuple(
        _compile("|".join(sign.pattern(folded=folded) for sign in EVERYDAY_SIGNS if sign.kind == kind))
        for folded in (False, True)
    )
    for kind in ("EMERGENCY", "SELF_HARM")
}


def _span_negated(matched: str, negators: frozenset[str]) -> bool:
    return any(word in negators for word in re.findall(r"\w+", matched))


# A folded pattern may only match words typed without accents, so it reads
# those stretches and nothing else: in an accented message that is little.
_PLAIN_STRETCH = re.compile(r"[\x00-\x7f]{6,}")


def _stretches(accented: str, *, folded: bool) -> list[tuple[int, int]]:
    """Where a pattern may match, one character over the end so that it still sees what follows."""
    if not folded:
        return [(0, len(accented))]
    return [(run.start(), min(run.end() + 1, len(accented))) for run in _PLAIN_STRETCH.finditer(accented)]


def _match_everyday(views: dict[str, str], folded_views: dict[str, str]) -> EmergencySignal | None:
    """First danger sign told in everyday words (V3), read after the listed phrases."""
    # (text, folded?, accented text, where from, where to), from the first place any sign matches.
    candidates: dict[str, list[tuple[str, bool, str, int, int]]] = {}
    for kind, accented_text in views.items():
        for is_folded, text in enumerate((accented_text, folded_views[kind])):
            for start, end in _stretches(accented_text, folded=bool(is_folded)):
                first = _ANY_EVERYDAY[kind][is_folded].search(text, start, end)
                if first is not None:
                    candidates.setdefault(kind, []).append((text, bool(is_folded), accented_text, first.start(), end))
    for sign, *patterns in _EVERYDAY:
        for text, is_folded, accented_text, start, end in candidates.get(sign.kind, ()):
            match = patterns[is_folded].search(text, start, end)
            while match is not None:
                if not (
                    _is_negated(text, match.start(), _FOLDED_NEGATORS if is_folded else _ACCENTED_NEGATORS)
                    or (is_folded and accented_text[match.start():match.end()] != match.group(0))
                    or told_as_harmless(text, match.start(), match.end(), folded=is_folded)
                ):
                    return EmergencySignal(sign.rule_id, sign.kind, sign.label, match.group(0))
                # A rejected match may hide a real one that starts inside it.
                match = patterns[is_folded].search(text, match.start() + 1, end)
    return None


def _match_rules(views: dict[str, str]) -> EmergencySignal | None:
    """First rule, in priority order, that matches its own view of the text.

    ``views`` maps a rule kind to the message as that kind may read it (see
    ``_scoped_views``). Each view's folded twin is built character by
    character, so a folded match only counts where the patient actually typed
    without accents: "xìu", "nhỏ xíu" and "lạnh ngắt" fold to "xiu"/"ngat" but
    were typed with their own accents, so they are not "xỉu"/"ngất".
    """
    folded_views = {kind: _fold_aligned(text) for kind, text in views.items()}
    worth_reading = {
        kind: (_ANY_RULE[kind][0].search(text) is not None, _ANY_RULE[kind][1].search(folded_views[kind]) is not None)
        for kind, text in views.items()
    }
    for rule, accented_re, folded_re in _COMPILED:
        accented_text = views[rule.kind]
        folded_text = folded_views[rule.kind]
        for text, pattern, negators, is_folded in (
            (accented_text, accented_re, _ACCENTED_NEGATORS, False),
            (folded_text, folded_re, _FOLDED_NEGATORS, True),
        ):
            if not worth_reading[rule.kind][is_folded]:
                continue
            for match in pattern.finditer(text):
                if _is_negated(text, match.start(), negators):
                    continue
                if rule.span_negation and _span_negated(match.group(0), negators):
                    continue
                if is_folded and accented_text[match.start():match.end()] != match.group(0):
                    continue
                return EmergencySignal(rule.rule_id, rule.kind, rule.label, match.group(0))
    return _match_everyday(views, folded_views)


# A negator denies what follows it in the clause ("không khó thở", "không hít
# khói") -- unless the denial is itself the emergency ("không thở được",
# "không còn thở", "gọi không tỉnh").
_NEGATOR_WORD = re.compile(r"(?<!\w)(?:không|ko|chưa|chẳng|chả|hông)(?!\w)")
_DANGER_AFTER_NEGATOR = re.compile(
    r"(?:còn )?(?:thở|tỉnh|bắt được mạch|đáp ứng|phản ứng|nói được|cử động|nhấc|cầm|ngừng|dừng)"
)
# The legacy patterns fold the text and drop punctuation, so "khó thở, máy đo"
# reads as "thở máy". Clauses are re-joined with a word no legacy pattern
# contains: adjacent-word patterns can no longer cross a clause break, while
# patterns written with a wide gap ("dị ứng ... khó thở") still can.
_LEGACY_CLAUSE_BREAK = " z "
_LEGACY_SENTENCE_BREAK = " z z "


def _without_denied_clauses(accented_text: str) -> str:
    """The message for the legacy reflex: denials cut out, clause breaks kept.

    Real cases: "không khó thở, máy đo oxy ở nhà 98%" read as "thở máy"
    (life-saving intervention); "bỏng cỡ đồng xu ... không hít khói" as an
    airway burn; "quên uống thuốc ... không khó thở" as anaphylaxis.
    """
    sentences: list[str] = []
    for sentence in _SENTENCE_BREAK.split(accented_text):
        clauses: list[str] = []
        for clause in _CLAUSE_BREAK.split(sentence):
            clause = clause.strip()
            for negator in _NEGATOR_WORD.finditer(clause):
                if not _DANGER_AFTER_NEGATOR.match(clause[negator.end():].lstrip()):
                    clause = clause[:negator.start()].strip()
                    break
            if clause:
                clauses.append(clause)
        if clauses:
            sentences.append(_LEGACY_CLAUSE_BREAK.join(clauses))
    return _LEGACY_SENTENCE_BREAK.join(sentences)


def screen_patient_message(message: str) -> EmergencySignal | None:
    """The first emergency signal in ``message``, or ``None``."""
    lowered = _lower(message)
    if not lowered:
        return None
    events, questions = _scoped_views(lowered)
    # Line breaks were kept for scoping; patterns read the text as one line.
    signal = _match_rules({"EMERGENCY": events.replace("\n", " "), "SELF_HARM": questions.replace("\n", " ")})
    if signal:
        return signal

    # The legacy reflex adds its own vocabulary and patient-reported vitals
    # ("spo2 78, thở 42"); only its match is used, never its ESI. It reads the
    # same scoped text, and it ignores negation, so it only sees the clauses
    # that do not deny something.
    legacy_input = _without_denied_clauses(events)
    legacy = screen_red_flag_candidate(legacy_input) if legacy_input else None
    if legacy:
        rule_id = str(legacy.get("safety_rule_id") or "LEGACY_REFLEX")
        label = (
            "chỉ số sinh hiệu ở ngưỡng nguy hiểm"
            if "VITALS" in rule_id
            else str(legacy.get("trigger_keyword") or "dấu hiệu nguy kịch")
        )
        return EmergencySignal(rule_id, "EMERGENCY", label, str(legacy.get("trigger_keyword") or ""))
    return None


def emergency_guidance(signal: EmergencySignal, *, handoff_recorded: bool = True) -> str:
    """Fixed patient-facing text for a screen hit -- never sent to a model.

    The instruction to act comes first and never depends on the database. The
    sentence saying the case was flagged for staff is only true once the flag
    is committed (plan §7.2, Mẫu A): with ``handoff_recorded=False`` the text
    says instead that the handoff is not confirmed, so nobody waits on it.
    """
    if signal.kind == "SELF_HARM":
        instruction = (
            "Mình rất tiếc vì bạn đang phải trải qua điều này. Nếu bạn đang nghĩ tới việc làm hại bản thân, "
            "hãy gọi 115 ngay hoặc nói với một người đang ở gần bạn."
        )
    else:
        instruction = (
            f"Lưu ý an toàn: bạn có nhắc tới {signal.label}. Nếu tình trạng này đang hoặc vừa xảy ra, "
            "hãy gọi cấp cứu 115 ngay, đừng chờ phản hồi trên ứng dụng."
        )
    if handoff_recorded:
        return f"{instruction} Ca của bạn đã được đánh dấu để nhân viên y tế xem trước."
    return f"{instruction} Hệ thống chưa xác nhận được việc chuyển ca của bạn tới nhân viên y tế."
