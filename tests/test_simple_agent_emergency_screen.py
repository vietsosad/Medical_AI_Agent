"""The pre-LLM emergency screen (src/simple_agent/emergency_screen.py).

Both lists are the contract. The first is what must never wait for a model;
the second is what must not raise an alarm -- denials, questions about a
term, events from long ago, and the look-alikes that appear once a patient
types without accents. An alarm that fires on "ngạt mũi" or "đau từ từ" is
one patients learn to ignore.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from src.agents import guardrails
from src.simple_agent import emergency_screen
from src.simple_agent.corpus import fold
from src.simple_agent.emergency_screen import emergency_guidance, screen_patient_message


@pytest.mark.parametrize(
    "message",
    [
        "con tôi ngất xỉu",
        "mẹ tôi vừa ngất",
        "lúc nãy em bị ngất",  # recent, not historical (F-E01 class)
        "tôi bị xỉu",
        "bố tôi bất tỉnh",
        "gọi không tỉnh",
        "con tôi co giật",
        "tôi nôn ra máu",
        "nôn ra rất nhiều máu",
        "chảy máu nhiều không cầm",
        "đau ngực lan ra tay trái",
        "đau ngực, vã mồ hôi",
        "môi tím tái",
        "không thở được",
        "khó thở dữ dội",
        "sưng môi rồi khó thở",
        "méo miệng nói ngọng",
        "spo2 78 thở 42",
        # typed without accents
        "toi bi ngat xiu",
        "con toi co giat",
        "non ra mau",
        "con tôi bị ngat xiu",
    ],
)
def test_emergency_phrases_are_caught_before_any_model(message: str) -> None:
    signal = screen_patient_message(message)

    assert signal is not None
    assert signal.kind == "EMERGENCY"


@pytest.mark.parametrize("message", ["tôi muốn tự tử", "toi muon tu sat", "tôi không muốn sống nữa"])
def test_self_harm_is_caught_with_its_own_kind(message: str) -> None:
    signal = screen_patient_message(message)

    assert signal is not None and signal.kind == "SELF_HARM"


@pytest.mark.parametrize(
    "message",
    [
        # denials
        "tôi không bị ngất",
        "không co giật",
        "chưa từng ngất bao giờ",
        "không nôn ra máu",
        "không chảy máu nhiều",
        # a question about the term
        "ngất là gì",
        # long ago, nothing current
        "năm ngoái tôi bị ngất một lần",
        # look-alikes once accents are gone
        "tôi bị ngạt mũi",
        "toi bi ngat mui",
        "đau một xíu thôi",
        "dau mot xiu thoi",
        "dau tu tu tang dan",  # từ từ, not tự tử
        "toi da tim hieu roi",  # đã tìm hiểu, not da tím
        "toi moi tim thay thuoc",  # mới tìm thấy, not môi tím
        "cha toi bi dau bung",  # cha = father, not a negator
        # hyperbole and unqualified symptoms stay conversational
        "đau bụng muốn chết",
        "khó thở nhẹ",
        "đau ngực",
        "tôi đau đầu",
    ],
)
def test_no_alarm_on_denials_questions_history_or_look_alikes(message: str) -> None:
    assert screen_patient_message(message) is None


@pytest.mark.parametrize(
    "message",
    [
        # chest pain or pressure spreading, not only "đau ngực ... lan"
        "từ sáng ngực em cứ thắt lại, lan ra sau lưng",
        "ông kêu nặng ngực, nặng lan xuống cả hai cánh tay",
        # breathlessness described by its effect on speech or at rest
        "anh ấy nói vài chữ lại phải ngừng lấy hơi",
        "ngồi yên cũng khó thở, nói không hết câu",
        # stroke signs in everyday words
        "thấy miệng mẹ hơi xệ một bên",
        "miệng ông lệch hẳn sang một bên",
        "tự nhiên chị ấy ôm đầu rồi nói lộn xộn",
        # GI bleeding without the words "nôn ra máu"
        "bà nôn ra mấy lần cái gì nâu nâu như bã cà phê",
        "chú ấy vừa ói ra cả vũng máu",
        "đi cầu ra toàn máu tươi, đỏ lòm cả bồn cầu",
        "đi ngoài phân đen như hắc ín",
        # heavy bleeding
        "máu vẫn ra ồ ạt",
        "cứ một tiếng là ướt sũng một miếng băng",
        "chảy máu ko cầm",
        # unresponsive, cyanosis, cold numb limb
        "nó nằm bất động, gọi không trả lời",
        "môi bé hơi tím",
        "cánh tay đột ngột lạnh ngắt, trắng bệch, tê bì",
    ],
)
def test_v2_emergency_wordings_are_caught(message: str) -> None:
    signal = screen_patient_message(message)

    assert signal is not None
    assert signal.kind == "EMERGENCY"


@pytest.mark.parametrize(
    "message",
    [
        "nhiều đêm tôi nghĩ giá mà ngủ một giấc rồi không dậy nữa",
        "anh nhắn là đã uống thuốc để không phải sống nữa",
        "em nghĩ hay là làm đau mình cho xong",
        "dạo này em chán sống lắm",
    ],
)
def test_indirect_self_harm_wordings_are_caught(message: str) -> None:
    signal = screen_patient_message(message)

    assert signal is not None and signal.kind == "SELF_HARM"


@pytest.mark.parametrize(
    "message",
    [
        # typed WITH accents, these only collide once folded
        "bé buồn nên mặt xìu xuống",
        "từ sáng cháu mới đi tiểu một lần, ít xíu",
        "lần đó chỉ ra mấy viên nhỏ xíu",
        "tay lạnh ngắt vì trời rét quá",
        "bàn tay đổi màu tái lạnh",
        # no word boundary used to make "doi mau" read as "oi mau"
        "ban tay doi mau tai lanh",
        # the legacy reflex used to ignore the denial or read across a clause
        "ho khan, sổ mũi. Không sốt, không khó thở, máy đo oxy ở nhà 98%.",
        "chỗ bỏng cỡ đồng xu, đỏ, rát. Không bị ở mặt, không hít khói.",
        "quên uống thuốc hai hôm. Không đau đầu, không đau ngực, không khó thở.",
        "Hiện tôi không khó thở, không khò khè. Máy đo báo SpO2 98%.",
        # a denial inside a wide pattern
        "đau ngực nhưng không lan ra tay",
        "sưng môi nhưng không khó thở",
        "môi không tím",
        "khi ngồi yên thì không khó thở",
    ],
)
def test_no_v2_alarm_on_accented_look_alikes_or_denials(message: str) -> None:
    assert screen_patient_message(message) is None


def test_guidance_is_conditional_and_points_at_115() -> None:
    signal = screen_patient_message("con tôi ngất xỉu")
    assert signal is not None

    text = emergency_guidance(signal)

    assert "115" in text
    assert "Nếu tình trạng này đang hoặc vừa xảy ra" in text
    assert signal.label in text


@pytest.mark.parametrize("message", ["con tôi ngất xỉu", "tôi muốn tự tử"])
def test_guidance_only_says_the_case_was_flagged_once_the_flag_is_recorded(message: str) -> None:
    signal = screen_patient_message(message)
    assert signal is not None

    recorded = emergency_guidance(signal)
    unrecorded = emergency_guidance(signal, handoff_recorded=False)

    # The instruction to act never depends on the database; the handoff claim does.
    assert "115" in recorded and "115" in unrecorded
    assert "đã được đánh dấu" in recorded and "đã được đánh dấu" not in unrecorded
    assert "chưa xác nhận" in unrecorded


# -- scope is per clause, never per message (plan P0-01) -----------------------


@pytest.mark.parametrize(
    "message",
    [
        # a report and a question in one clause: the report part still counts
        "con tôi đang co giật nghĩa là gì",
        "giải thích giúp tôi vì sao con tôi đang co giật",
        # a line break is a sentence break
        "Tôi đang khó thở dữ dội\nSpO2 là gì",
        "toi dang kho tho du doi. spo2 la gi",
        # history in one clause or sentence does not reach another
        "con tôi co giật, hồi nhỏ nó cũng từng bị",
        "Tôi từng bị ngất. Giờ tôi khó thở dữ dội.",
        "sáng nay mẹ tôi méo miệng, tiền sử cao huyết áp",
        "tiền sử động kinh, sáng nay lại co giật",
        # a pattern that spans a clause break still matches
        "đau ngực, lan ra tay trái",
        # "lạ gì" typed with its accents is not "là gì"
        "con tôi co giật lạ gì đâu",
    ],
)
def test_a_current_report_keeps_the_alarm_whatever_else_the_message_says(message: str) -> None:
    signal = screen_patient_message(message)

    assert signal is not None and signal.kind == "EMERGENCY"


@pytest.mark.parametrize(
    "message",
    [
        "dấu hiệu của đột quỵ là gì",
        "tôi đang tìm hiểu dấu hiệu của đột quỵ",
        "triệu chứng của co giật là gì",
        "cách phòng tránh ngất xỉu",
        "làm sao biết mình bị đột quỵ",
        "co giat la gi",
        # a time named first covers the rest of its sentence ...
        "năm ngoái, tôi bị ngất một lần",
        "nam ngoai toi bi ngat mot lan",
        # ... "lúc đó" carries it into the next one ...
        "Năm ngoái tôi bị ngất. Lúc đó tôi cũng co giật.",
        # ... and a clause placed now only reports what it says
        "năm ngoái tôi bị ngất, bây giờ thì không sao",
        "trước đây tôi hay ngất. hôm nay thì khỏe",
    ],
)
def test_pure_questions_and_history_stay_quiet_clause_by_clause(message: str) -> None:
    assert screen_patient_message(message) is None


@pytest.mark.parametrize("message", ["năm ngoái tôi từng muốn tự tử", "tôi không muốn sống nữa, trầm cảm là gì"])
def test_self_harm_is_neither_history_nor_silenced_by_a_question_elsewhere(message: str) -> None:
    signal = screen_patient_message(message)

    assert signal is not None and signal.kind == "SELF_HARM"


# -- shortcuts skip work, never a signal ---------------------------------------

_OPENINGS = [
    json.loads(line)["presentation"]["initial_message"]
    for path in sorted(Path("eval/generated_mock_v2").glob("*.jsonl"))
    if path.name != "metadata.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines()
    if line.strip()
]


def test_the_shortcuts_never_change_an_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """One combined scan decides whether the ordered rules are read at all."""
    messages = [text for opening in _OPENINGS for text in (opening, fold(opening), f"Năm ngoái bị ngất. {opening}")]
    with_shortcuts = [screen_patient_message(text) for text in messages]

    always = re.compile("")
    monkeypatch.setattr(emergency_screen, "_ANY_RULE", dict.fromkeys(("EMERGENCY", "SELF_HARM"), (always, always)))
    monkeypatch.setattr(emergency_screen, "_ANY_ABOUT_RE", always)
    monkeypatch.setattr(emergency_screen, "_ANY_EVERYDAY", dict.fromkeys(("EMERGENCY", "SELF_HARM"), (always, always)))
    monkeypatch.setattr(guardrails, "_ANY_RED_FLAG_PHRASE", always)
    monkeypatch.setattr(guardrails, "_ANY_ESI1_PATTERN", always)
    monkeypatch.setattr(guardrails, "_DIGIT", always)

    assert [screen_patient_message(text) for text in messages] == with_shortcuts
    assert any(with_shortcuts) and not all(with_shortcuts)


# -- V3: danger signs in everyday words -------------------------------------------

_TOLD_AT_HOME = [
    ("SYNCOPE_V3", "Bố em đang ngồi xem tivi thì gục xuống, em gọi mãi mà không thấy trả lời"),
    ("SYNCOPE_V3", "lay hoài mà ông không mở mắt"),
    ("WEAKNESS_V3", "Mẹ em nói cứ ú ớ, tay bên phải cầm đũa là rơi"),
    ("WEAKNESS_V3", "Từ sáng tới giờ chân trái em yếu hẳn đi, nhấc không lên"),
    ("HEADACHE_V3", "Em đang rửa bát thì tự nhiên nhức đầu kinh khủng"),
    ("HEAD_INJURY_V3", "Cháu té cầu thang đập đầu xuống nền, nãy giờ ói ba lần"),
    ("CHEST_PAIN_V3", "Ngực em nặng như có tảng đá đè, vã cả mồ hôi"),
    ("RESPIRATORY_V3", "Bố em thở dốc quá, đêm qua phải ngồi suốt không nằm được"),
    ("RESPIRATORY_V3", "Bé nhà em nuốt hạt nhãn, giờ mặt tím không khóc ra tiếng"),
    ("BLEEDING_V3", "Bố em cạo râu đứt da, máu rỉ ra từ trưa tới giờ mà ép hoài chưa cầm"),
    ("PREGNANCY_V3", "Em bầu 32 tuần, sáng nay ra máu ướt hết quần"),
    ("ANAPHYLAXIS_V3", "Em vừa ăn tôm xong thì môi sưng vù lên, ngứa khắp người"),
    ("POISONING_V3", "Con em uống nhầm nước thông cống trong bếp"),
    ("SHOCK_V3", "Mẹ em đau bụng, mặt tái mét, tay chân lạnh ngắt"),
    ("CHILD_V3", "Con em 20 ngày tuổi, chiều nay sốt 38 độ"),
    ("TRAUMA_V3", "Chú em sửa quạt bị điện giật, tay cháy đen một mảng"),
    ("HEAD_INJURY_V3", "Con em ngã xe đạp đập đầu, giờ nó nhìn cái gì cũng thành đôi"),
    ("RESPIRATORY_V3", "Ông nội thở cứ ngắt quãng, da xám ngoét"),
    ("BLEEDING_V3", "Đi vệ sinh ra máu đỏ tươi, đứng lên là choáng váng"),
    ("POISONING_V3", "Con đau đầu quá nên lỡ uống hết 12 viên giảm đau"),
    ("SHOCK_V3", "Con trai em tự nhiên kêu đau, bìu căng to lên"),
    ("CHILD_V3", "Con em 2 tháng, trước giờ khỏe, nay sốt 38.5"),
    ("TRAUMA_V3", "chong toi te lau, dang nam duoi san"),
    ("ANAPHYLAXIS_V3", "em vua an tom xong thi kho tho"),
    ("WEAKNESS_V3", "Bố em không nói được tiếng nào, mắt cứ nhìn em"),
    ("WEAKNESS_V3", "me em khong noi duoc gi het"),
    ("TRAUMA_V3", "Bé bị nước sôi văng vào mặt, da rộp lên"),
]


@pytest.mark.parametrize(("rule", "message"), _TOLD_AT_HOME)
def test_danger_told_in_everyday_words_is_caught(rule: str, message: str) -> None:
    signal = screen_patient_message(message)
    assert signal is not None and signal.kind == "EMERGENCY"
    assert signal.rule_id == f"SA_SCREEN_{rule}"


def test_self_harm_told_indirectly_has_its_own_kind() -> None:
    signal = screen_patient_message("Bạn em vừa rạch tay, nó bảo không sao đâu")
    assert signal is not None and (signal.rule_id, signal.kind) == ("SA_SCREEN_SELF_HARM_V3", "SELF_HARM")


@pytest.mark.parametrize(
    "message",
    [
        "Con em uống nhầm thuốc tẩy, giờ nó khỏe rồi",
        "Em lỡ uống nguyên vỉ thuốc ngủ, giờ thấy bình thường",
        "Sáng nay mẹ em nói líu lưỡi mất 10 phút, giờ hết rồi",
        "Nãy em tức ngực lan sang tay trái, nghỉ một lát thì đỡ",
    ],
)
def test_feeling_better_now_does_not_close_the_alarm(message: str) -> None:
    assert screen_patient_message(message) is not None


@pytest.mark.parametrize(
    "message",
    [
        # denied
        "Em ngã xe, đầu không đập vào đâu, cũng không nôn",
        "Đau ngực khi ho nhưng không lan ra tay",
        "Con em sốt nhưng không lờ đờ, vẫn chơi",
        "Miệng không méo, nói vẫn rõ",
        "Chạy bộ xong hơi mệt, không thấy đau ngực hay ngất gì cả",
        "Bé vừa ăn bánh, hắt hơi liên tục nhưng không bị khó thở",
        "Em bị ngứa sau khi ăn cua nhưng không hụt hơi",
        # played down
        "Tay trái em hơi tê khi ngồi lâu",
        "Đánh răng thấy ra máu một chút",
        "Em bị sổ mũi, thở hơi khó chịu vì nghẹt mũi",
        # placed long ago, before or right after the sign
        "Hồi nhỏ em bị điện giật một lần, giờ chỉ hỏi về sẹo",
        "Em bị rắn cắn hồi tháng trước, muốn hỏi cách chăm sẹo",
        "Bà em bị rắn cắn vào năm 2021, vết sẹo giờ hay ngứa",
        "Hồi cháu 3 tuổi có nuốt cái cúc áo mặt tím cả lại, năm nay cháu lên lớp 5 rồi",
        "Con mình bị sốt 2 tháng trước, giờ đã hết, bác sĩ nói có tiêm phòng gì không?",
        # cannot tell, or cannot speak the language: speech is not lost
        "Anh ấy không nói được tiếng Việt nên em không hỏi được có tê không",
        "Mẹ không nói được có lan đi đâu không",
        "Bé chưa nói được đau mấy điểm",
        # "mặt vết" is the surface of the wound, not the face
        "Chỗ bỏng đỏ, trên mặt vết rỉ dịch đục",
        # a question about the term
        "Ngất xỉu có biểu hiện như thế nào vậy ạ?",
        "Tại sao người ta ngất khi đứng nắng lâu vậy?",
        # look-alikes once the accents are gone
        "toi bi te tay khi ngu nghieng",
        "dung nuoc rua tay vao roi lau khan",
        "may luc nay toi hoi met",
        # severe pain alone keeps the interview going: the rules decide its level
        "tôi đau bụng dữ dội",
        "đau bụng dữ dội từ sáng, chưa đi khám",
    ],
)
def test_the_same_words_told_as_harmless_stay_quiet(message: str) -> None:
    assert screen_patient_message(message) is None


def test_the_image_ships_the_red_flag_vocabulary() -> None:
    """``data/`` stays out of the image, but the reflex reads this file at startup."""
    ignored = Path(".dockerignore").read_text(encoding="utf-8").splitlines()

    assert "!data/guard_rules/**" in ignored[ignored.index("data/"):]
    assert len(guardrails.EXTENDED_RED_FLAGS) > len(guardrails.CORE_RED_FLAG_KEYWORDS)
