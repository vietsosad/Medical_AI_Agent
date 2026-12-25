"""V3 of the emergency vocabulary: danger signs the way people tell them at home.

V1 and V2 (``emergency_screen._RULES``) list phrases. On openings written by
models that had never seen them they caught one emergency in four: "nói cứ lí
nhí không ra tiếng" is no listed phrase. V3 describes a sign by its parts,
which may stand apart in a sentence ("tay trái ... tê bì", "máu ... không
cầm"). The same words also turn up in mild, old and finished complaints, so a
match counts only if the storyteller does not deny it, play it down or date it
back (``told_as_harmless``). "Giờ đỡ rồi" does not count as harmless: a stroke
sign, a chest pain or a poisoning that eased is still for a human to look at.

Written on ``dev`` of eval/screen_openings and on the generated_mock_v2 train
and validation splits, never on a set that is scored. Engineering vocabulary,
PENDING_CLINICAL_REVIEW, like the rest of the screen: a hit asks a human to
look now and never names a triage level.

A template is written with accents. ``<name>`` stands for a part that needs
its own spelling once accents are gone, because folding collides: "tê" with
"té", "lả" with "là", "cứng" with "cũng", "tím" with "tim", "rơi lầu" with "rồi lau".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .corpus import fold

_NEVER = r"(?!)"


def _auto(accented: str) -> tuple[str, str]:
    return accented, fold(accented)


_PARTS: dict[str, tuple[str, str]] = {
    # Up to N characters of the same sentence, or of the message, then a new word.
    "near": (r"[^.?!\n]{0,45}(?<!\w)",) * 2,
    "far": (r"[^.?!\n]{0,90}(?<!\w)",) * 2,
    "anywhere": (r"[^?!]{0,120}(?<!\w)",) * 2,
    "no": _auto(r"(?:không|ko|k|hông|hổng|hong|chẳng|chưa)"),
    "sudden": _auto(r"(?:tự nhiên|tự dưng|bỗng(?: nhiên| dưng)?|đột nhiên|đột ngột|bất ngờ|thình lình)"),
    "falls": (r"(?:ngã|té|gục|quỵ|khuỵu|khụy|lăn ra)(?! xe)", r"(?:nga|guc|khuyu|lan ra|te (?:xuong|lan|nga))(?! xe)"),
    "vomits": (
        r"(?:(?<!buồn )nôn|ói)",
        r"(?:(?<!buon )non|oi) (?:mua|oi|ra|lien|hoai|suot|het|khan|hai|ba|may|\d)",
    ),
    "weak": (r"(?:tê|yếu|liệt|rũ|buông thõng|cứng đơ)", r"(?:te (?:bi|ran|cung|dai|liet|het)|yeu|liet|cung do)"),
    "drowsy": (
        r"(?:mê man|hôn mê|lịm|lơ mơ|mê sảng|mê mê|lả|li bì|lì bì|lờ đờ|ngủ gà)",
        r"(?:me man|hon me|lim|lo mo|me sang|met la|li bi|lo do|ngu ga)",
    ),
    "pale": (
        r"(?:(?:mặt|người|da|môi)(?: \S+){0,2} (?:tái|xanh (?:mét|lè|lét|tái|ngắt|lại|nhợt|xám|như tàu lá)|xám(?: ngoét| xịt)?|trắng bệ(?:ch|t)|nhợt)"
        r"|(?:mặt|môi)(?: \S+){0,2} tím(?! bầm))",
        r"(?:mat|nguoi|da|moi)(?: \S+){0,2} (?:tai (?:met|xanh|ngat|nhot|nhat)|xanh (?:met|le|let|ngat|nhot|xam)|trang be(?:ch|t)|nhot|tim tai|tim ngat)",
    ),
    "cold_limbs": _auto(r"(?:tay chân|chân tay|người|toàn thân)(?: \S+){0,3} lạnh (?:toát|ngắt|hết|run|tanh)"),
    "sweats": _auto(r"(?:vã (?:cả |hết )?mồ hôi|mồ hôi (?:\S+ ){0,2}(?:lạnh|hột)|toát (?:hết )?mồ hôi)"),
    "breathless": (
        r"(?:khó thở|(?<!hơi )thở (?:\S+ ){0,3}(?:dốc|gấp|khò khè|khè khè|rít|hổn hển|khó(?! chịu)|yếu|ngáp|thoi thóp)|hụt hơi|ngạt(?! mũi)|nghẹt thở"
        r"|(?:không|ko|hông|chẳng) thở (?:\S+ )?(?:được|nổi))",
        r"(?:kho tho|(?<!hoi )tho (?:\S+ ){0,3}(?:doc|gap|kho khe|khe khe|rit|hon hen|kho(?! chiu)|yeu|ngap|thoi thop)|hut hoi|ngat tho|nghet tho"
        r"|(?:khong|ko|hong|chang) tho (?:\S+ )?(?:duoc|dc|noi))",
    ),
    "breath_fails": _auto(
        r"(?:thở (?:\S+ ){0,2}ngắt quãng|(?:hơi )?thở (?:rất |quá )?(?:thoi thóp|ngáp)|(?:thở|hít) (?:không|ko|chẳng) (?:ra(?: hơi)?|vô|vào|nổi)|nghẹt hơi)"
    ),
    "cannot_rise": _auto(
        r"(?:không|ko|hông|chẳng) (?:\S+ ){0,2}(?:đứng|ngồi|dậy|nhấc)(?: \S+){0,2} (?:được|đc|dc|nổi|vững)"
    ),
    "worst": (
        r"(?:dữ dội|dữ lắm|kinh khủng|khủng khiếp|quằn quại|chịu (?:hết|không) (?:được|nổi)|không chịu (?:được|nổi)"
        r"|như (?:xé|búa)|muốn (?:vỡ|nổ)|chưa từng|chưa bao giờ)",
        r"(?:du doi|du lam|kinh khung|khung khiep|quan quai|khong chiu (?:duoc|noi)|nhu bua|muon (?:vo|no)|chua tung|chua bao gio)",
    ),
    "bleeds": _auto(
        r"(?:máu(?: \S+){0,6} (?:chảy|ra|phun|trào|rỉ|tuôn|xối|thấm)|(?:chảy|ra|rỉ|tuôn|phun|trào|ứa) (?:\S+ ){0,2}máu)"
    ),
    "keeps_on": _auto(
        r"(?:(?:không|ko|k|hông|chẳng|chưa) (?:\S+ ){0,2}(?:cầm|ngừng|dừng|ngớt|dứt|hết|bớt|ngưng)|liên tục|hoài|ròng ròng|xối xả|ào ào|ồ ạt"
        r"|lênh láng|đầm đìa|thành (?:tia|dòng|vòi)|quá trời|nhiều (?:quá|lắm|dữ)|rất nhiều|ướt (?:đẫm|sũng|hết|cả))"
    ),
    "face_swells": (
        r"(?:(?:mặt|môi|lưỡi|họng|mí mắt|mồm)(?: \S+){0,4} (?:sưng|phù|phồng)|(?:sưng|phù|phồng)(?: \S+){0,3} (?:mặt|môi|lưỡi|họng))",
        r"(?:(?:mat|luoi|hong|mi mat)(?: \S+){0,3} sung|moi sung|sung(?: \S+){0,3} (?:mat|moi|luoi|hong))",
    ),
    "exposed": (r"(?:ăn|uống|tiêm|chích|đốt|cắn|dị ứng|bôi)", r"(?:an|uong|tiem|chich|ong dot|kien dot|di ung)"),
    "with_child": (
        r"(?:bầu|mang thai|thai|chửa|(?:mới|vừa|sau|sau khi) (?:sinh|đẻ)|(?:sinh|đẻ) xong)",
        r"(?:bau|mang thai|thai|(?:moi|vua|sau|sau khi) sinh|sinh xong)",
    ),
    "child": (r"(?:bé|con|cháu|trẻ|nhóc)", r"(?:be|con|chau|tre)"),
    # "không nói được tiếng Việt", "không nói được có đau không": no loss of speech.
    "can_say": _auto(r"(?:được|đc|dc)(?! (?:tiếng (?:việt|kinh|anh|pháp|trung|phổ thông)|có|là|rằng|đau|mấy))"),
    "falls_from_height": (
        r"(?:ngã|té|rơi)(?: \S+){0,4} (?:tầng|mái|giàn giáo|lầu|trên cao)",
        r"(?:(?:nga|te|roi)(?: \S+){0,4} (?:(?:tu|tren) (?:\S+ ){0,2}(?:tang|mai|lau|cao)|gian giao)|(?:nga|te) lau)",
    ),
    # "2 tháng" is an age, "2 tháng trước" and "2 tháng nay" are dates.
    "newborn": _auto(r"(?:sơ sinh|(?:\d+|mấy|vài) ngày tuổi|(?:mới )?(?:[12]|một|hai) tháng(?: tuổi)?(?! (?:trước|nay|qua))|mới (?:đẻ|sinh) (?:\S+ ){0,2}(?:ngày|tuần))"),
}


@dataclass(frozen=True)
class EverydaySign:
    rule_id: str
    kind: str
    label: str  # Vietnamese, fixed; shown to the patient and the nurse
    template: str

    def pattern(self, *, folded: bool) -> str:
        """The template as a regular expression; its last word must be a whole one."""
        text = fold(self.template) if folded else self.template
        return f"(?:{re.sub(r'<([a-z_]+)>', lambda name: _PARTS[name.group(1)][folded], text)})(?!\\w)"


EVERYDAY_SIGNS = (
    EverydaySign(
        "SA_SCREEN_SYNCOPE_V3", "EMERGENCY", "ngã quỵ, gọi không đáp hoặc lơ mơ",
        r"(?:<sudden>|đang (?:ngồi|đứng|ăn|nói|xem|nấu))<near><falls>|(?:ngã|té) (?:quỵ|gục|vật ra|lăn ra|sập|khuỵu)"
        r"|(?:gọi|lay|lắc|hỏi|kêu)(?: \S+){0,5} <no>(?: \S+){0,4} (?:trả lời|thưa|đáp|phản ứng|phản hồi|nhúc nhích|tỉnh|mở mắt|dậy(?! đi))"
        r"|(?:gọi|lay)(?: cũng| mãi| hoài)? <no> biết(?: gì)?(?! (?:phải|làm|có|sao|ai))"
        r"|<no> (?:thấy |còn |hề |chịu ){0,2}(?:nhúc nhích|động đậy|phản ứng|phản hồi|tỉnh(?! ngủ)|mở (?:được )?mắt)"
        r"|nằm (?:\S+ ){0,2}bất động|(?:nằm|giờ|đang|cứ|người|rồi)(?: \S+){0,3} (?:mê man|hôn mê|lịm|lơ mơ|mê sảng)"
        r"|lịm (?:dần|người|hẳn|mất)|ngủ gà ngủ gật|gọi mãi mới",
    ),
    EverydaySign(
        "SA_SCREEN_WEAKNESS_V3", "EMERGENCY", "nói khó, méo mặt, hoặc yếu, tê, không cử động được tay chân",
        r"nói(?: \S+){0,4} (?:líu|ngọng|lè nhè|ú ớ|bập bẹ|lí nhí|lộn xộn|lung tung|lảm nhảm)|(?:nói )?(?:líu|đớ|thụt) lưỡi"
        r"|<no> (?:\S+ )?nói (?:chuyện )?(?:<can_say>|nổi|ra (?:lời|tiếng|chữ|câu)|thành (?:lời|tiếng|câu)|lời nào)"
        r"|(?:nói|miệng) (?:\S+ ){0,2}<no> (?:ra|nổi|rõ|thành)(?: \S+)?|<no> (?:\S+ )?(?:nổi|ra) (?:chữ|lời|câu)"
        r"|(?:mặt|miệng|mồm|mép)(?: \S+){0,3} (?:méo|lệch|xếch)"
        r"|(?:tay|chân|người)(?: \S+){0,4} (?:trái|phải|một bên|1 bên|nửa người|nửa bên)(?: \S+){0,6} <weak>"
        r"|(?:tê|yếu|liệt)(?: \S+){0,4} (?:một bên|1 bên|nửa (?:người|mặt|bên))"
        r"|(?:tay|chân|thân)(?: \S+){0,6} <no> (?:\S+ )?(?:cử động|nhúc nhích|động đậy|nhấc|di chuyển)|liệt (?:cả )?(?:tay|chân|người)",
    ),
    EverydaySign(
        "SA_SCREEN_HEADACHE_V3", "EMERGENCY", "đau đầu dữ dội hoặc kèm nôn, mờ mắt",
        r"(?:(?:đau|nhức) đầu|đầu(?: \S+){0,3} (?:đau|nhức))<far>(?:<vomits>|mờ mắt|mắt (?:\S+ )?(?:mờ|nhòe)|<cannot_rise>)"
        r"|(?:đau|nhức) đầu (?:\S+ ){0,2}<sudden>|<sudden><near>(?:đau|nhức) đầu (?:\S+ ){0,2}<worst>",
    ),
    EverydaySign(
        "SA_SCREEN_HEAD_INJURY_V3", "EMERGENCY", "chấn thương đầu kèm nôn, lơ mơ, choáng hoặc quên",
        r"(?:đập|va|té|ngã|rơi|đánh|trúng|phang|tông|đụng)<near>(?:đầu|gáy|thái dương)<anywhere>"
        r"(?:<vomits>|lơ mơ|ngủ gà|lúc mê|choáng(?: váng)?|hoa mắt|(?:nhìn|thấy) (?:\S+ ){0,5}đôi|<no> (?:nhớ|nhìn thấy)|hỏi đi hỏi lại|co giật|máu(?: \S+){0,4} (?:tai|mũi))"
        r"|(?:ngã|té|đập|đánh)<near>(?:chảy máu (?:\S+ ){0,2}đầu|đầu (?:\S+ ){0,3}(?:chảy|ra) máu)",
    ),
    EverydaySign(
        "SA_SCREEN_CHEST_PAIN_V3", "EMERGENCY", "đau ngực kèm khó thở, vã mồ hôi, tái, choáng hoặc lan ra tay",
        r"(?:(?:đau|tức|nặng|thắt|nhói|bóp|rát)(?: \S+){0,3} (?:ngực|tim)|ngực(?: \S+){0,4} (?:đau|tức|nặng|thắt|nhói|bóp|rát))<far>"
        r"(?:<breathless>|choáng(?: váng)?|chóng mặt|<vomits>|(?:cả|sang|xuống|lên|ra) (?:\S+ ){0,2}(?:tay|vai|hàm|cằm|lưng)|như (?:\S+ ){0,3}(?:bóp|đè|ép))"
        r"|(?:đau|tức|nặng|thắt|nhói|bóp|rát)(?: \S+){0,3} (?:ngực|tim)<anywhere>(?:<pale>|<cold_limbs>|<sweats>|<cannot_rise>)",
    ),
    EverydaySign(
        "SA_SCREEN_RESPIRATORY_V3", "EMERGENCY", "khó thở nặng, ngạt hoặc oxy máu thấp",
        r"<breathless> (?:\S+ ){0,2}(?:quá|lắm|dữ|luôn|dữ dội|liên tục)|<sudden><near><breathless>|(?:giờ|đang) (?:\S+ ){0,3}<breathless>"
        r"|<breathless><near>(?:phải ngồi|ngồi thẳng|<no> (?:nằm|ngủ)(?: \S+)?|<pale>)|<pale><near><breathless>|<breath_fails>"
        r"|(?:ho|khạc)(?: \S+){0,3} bọt hồng"
        r"|(?:nghẹn|hóc|sặc|nuốt|mắc (?:cổ|họng|xương))<far>(?:<pale>|<no> (?:thở|nói|khóc|kêu)(?: \S+)?|<no> ho (?:được|nổi)|trợn(?: mắt)?|ngạt)"
        r"|(?:spo2|oxy|oxi)(?: \S+){0,4} (?:[1-8]\d|9[01])(?![\d,./]*\d)",
    ),
    EverydaySign(
        "SA_SCREEN_PREGNANCY_V3", "EMERGENCY", "đang mang thai hoặc sau sinh mà ra máu, đau dữ, mờ mắt hoặc choáng",
        r"<with_child><far>(?:(?:ra|chảy) (?:\S+ ){0,2}máu|máu(?: \S+){0,2} (?:ra|chảy)|<pale>|<cold_limbs>|<breathless>|(?:hoa|mờ) mắt|mắt (?:\S+ ){0,2}(?:hoa|mờ)"
        r"|đau (?:bụng|đầu) (?:\S+ ){0,2}(?:quá|<worst>|lắm|dữ)|sốt cao|vỡ ối|co giật)"
        r"|máu<near><with_child>",
    ),
    EverydaySign(
        "SA_SCREEN_BLEEDING_V3", "EMERGENCY", "chảy máu nhiều hoặc không cầm được",
        r"<bleeds><near><keeps_on>|(?:ồ ạt|xối xả|rất nhiều|quá trời) (?:\S+ )?máu|(?:ép|đè|bóp|bịt|băng|nhét)<near>vẫn (?:\S+ ){0,2}(?:chảy|rỉ|thấm)"
        r"|(?:nôn|ói|mửa|ho|khạc)(?: \S+){0,3} máu|(?:đi (?:ngoài|cầu|tiêu)|ỉa)(?: \S+){0,3} máu(?: \S+)?"
        r"|<bleeds><far>(?:choáng(?: váng)?|<pale>|<cold_limbs>|<sweats>|mệt lả|lả (?:người|đi))|(?:tiểu|đái)(?: \S+){0,3} máu<far>(?:<worst>|sốt)"
        r"|phân (?:\S+ )?đen(?: \S+){0,3} (?:sệt|khắm|hắc ín|nhựa đường|bã cà phê)",
    ),
    EverydaySign(
        "SA_SCREEN_ANAPHYLAXIS_V3", "EMERGENCY", "sưng mặt, môi, họng hoặc khó thở sau khi ăn, uống thuốc hay bị đốt, bị rắn cắn",
        r"<exposed><far>(?:<face_swells>|<breathless>|(?:cổ họng|họng) (?:\S+ ){0,2}(?:nghẹn|thắt|khó nuốt|cứng)|<pale>|hoa (?:mắt|mặt))"
        r"|(?:ngứa|mẩn|mề đay|ban đỏ)<far>(?:<breathless>|choáng|lả|<pale>)|rắn (?:\S+ ){0,2}(?:cắn|đớp|mổ)",
    ),
    EverydaySign(
        "SA_SCREEN_POISONING_V3", "EMERGENCY", "uống nhầm hóa chất hoặc quá liều thuốc",
        r"(?:uống|nuốt|ăn)(?: \S+){0,4} (?:thuốc (?:diệt|trừ|chuột|tẩy|cỏ|sâu)|nước (?:lau|tẩy|rửa|thông|giặt|javel)|xăng|dầu hỏa|axit|hóa chất|pin|nam châm)"
        r"|(?:uống|nuốt)(?: \S+){0,4} (?:cả|nguyên|hết) (?:\S+ )?(?:vỉ|lọ|chai|hộp|nắm|vốc)|quá liều"
        r"|uống(?: \S+){0,2} thuốc(?: \S+){0,3} nhiều|uống nhiều thuốc"
        r"|(?:uống|nuốt)(?: \S+){0,3} (?:hết|cả|liền|luôn) (?:\S+ )?[1-9]\d viên|[1-9]\d viên(?: \S+){0,4} (?:cùng|một|1) (?:lúc|lần)"
        r"|(?:nước (?:lau|tẩy|rửa|thông|giặt)|tẩy|hóa chất|axit|thuốc trừ sâu)(?: \S+){0,4} vào (?:miệng|họng|mắt)"
        r"|(?:uống|nhậu|say)(?: \S+){0,3} (?:rượu|quá|bia)<far><no> (?:\S+ )?(?:tỉnh|dậy|nhúc nhích|biết gì|mở mắt)"
        r"|(?:tụt|hạ) đường(?: huyết)?<near>(?:lịm|run|lả|vã|<no> (?:tỉnh|mở))",
    ),
    EverydaySign(
        "SA_SCREEN_SHOCK_V3", "EMERGENCY", "tái nhợt, vã mồ hôi lạnh, tay chân lạnh hoặc lả người",
        r"(?:đau|<vomits>|tiêu chảy|đi ngoài|ngã|té|chóng mặt|bụng)<far>(?:<pale>|<cold_limbs>|<sweats>)|(?:<pale>|<cold_limbs>|<sweats>)<near>(?:đau|<vomits>)"
        r"|sốt<far>(?:<cold_limbs>|<pale>)|đau (?:\S+ )?bụng<near><cannot_rise>|(?:<vomits>|tiêu chảy|đi ngoài)<anywhere>(?:<cannot_rise>|mắt (?:\S+ ){0,2}(?:trũng|lõm)|<no> còn sức|kiệt sức)"
        r"|đau bìu|bìu(?: \S+){0,4} (?:đau|sưng|căng|to lên)|đau (?:\S+ )?biu|đau<far>bụng(?: \S+){0,4} cứng (?:đơ|như)|bụng(?: \S+){0,4} cứng (?:đơ|như)<far>đau",
    ),
    EverydaySign(
        "SA_SCREEN_CHILD_V3", "EMERGENCY", "trẻ lả, li bì, bỏ bú, tím hoặc sốt khi còn quá nhỏ",
        r"<child><far>(?:mềm (?:nhũn|oặt|xèo)|(?:bỏ|ngừng) bú|<no> (?:chịu )?(?:bú|phản ứng)|mắt (?:\S+ ){0,2}(?:trũng|lõm)|thóp (?:phồng|lõm)|trợn mắt)"
        r"|(?:<child><far>sốt|sốt<far><child>)<far><drowsy>|<newborn><far>(?:sốt|bỏ bú|<no> bú)|sốt<far><newborn>"
        r"|<child>(?: \S+){0,6} (?:thở yếu|lờ đờ|lịm|lả)",
    ),
    EverydaySign(
        "SA_SCREEN_TRAUMA_V3", "EMERGENCY", "tai nạn nặng, điện giật, đuối nước, bỏng nặng hoặc vết đâm sâu",
        r"điện (?:giật|đánh)|bị giật (?:điện|ngã|văng)|đuối nước|(?:rơi|ngã|té) (?:\S+ )?xuống (?:ao|hồ|sông|biển|giếng|bể)|bị chìm"
        r"|(?:bỏng|phỏng|nước sôi|cháy)<near>(?:mặt(?! (?:vết|da))|cả người|khắp người|nửa người|nặng|tuột da|lột da|bốc mùi)"
        r"|(?:axit|acid|hóa chất)<far>(?:bong tróc|ăn mòn|tuột da|lột da|cháy da)"
        r"|<falls_from_height>|xương(?: \S+){0,2} (?:lòi|đâm|thò|chọc)"
        r"|(?:đứt|cụt|đứt lìa|dập nát) (?:\S+ ){0,2}(?:ngón|bàn tay)|(?:đâm|bắn) (?:\S+ ){0,4}(?:bụng|ngực|cổ|mắt|đầu|lưng)",
    ),
    EverydaySign(
        "SA_SCREEN_SELF_HARM_V3", "SELF_HARM", "ý nghĩ hoặc hành vi tự làm hại bản thân",
        r"(?:tự|đang|vừa|nó|cứ|định) (?:\S+ )?(?:cắt|rạch|cứa) (?:\S+ )?(?:cổ tay|tay)(?! áo)|(?:cắt|rạch|cứa) cổ tay|làm liều"
        r"|(?:thư|lời) (?:tuyệt mệnh|vĩnh biệt)|nghĩ (?:đến|tới|về) (?:cái chết|chuyện chết)|sống(?: \S+){0,3} (?:làm gì nữa|không còn ý nghĩa|vô nghĩa)"
        r"|(?:uống|nuốt)(?: \S+){0,5} (?:để|cho) (?:chết|xong|đi luôn)",
    ),
)

# -- the same words, told as harmless -------------------------------------------

_BOUNDED = r"(?<!\w)(?:{})(?!\w)"


def _both(accented: str, folded: str | None = None) -> tuple[re.Pattern[str], re.Pattern[str]]:
    return re.compile(_BOUNDED.format(accented)), re.compile(_BOUNDED.format(folded or fold(accented)))


# "hơi" the adverb, not "hụt hơi", "mồ hôi" or "ra hơi".
_MINOR = _both(
    r"(?<!hụt )(?<!ra )hơi(?! (?:thở|nhiều))|nhẹ|chút|tí|tý|tẹo|xíu|thoáng qua|lâm râm|ít|vài (?:vệt|giọt)|nhỏ giọt|thỉnh thoảng|thi thoảng|lâu lâu|hay bị",
    r"(?<!hut )(?<!ra )(?<!mo )hoi (?:dau|met|nhuc|te|kho|choang|chong)|nhe|chut|xiu|thoang qua|lam ram|it|vai (?:vet|giot)|nho giot|thinh thoang|thi thoang|lau lau|hay bi",
)
_LONG_BEFORE = _both(
    r"(?:(?:\d+|mấy|vài|nhiều|cả|gần|hơn|chục) (?:tháng|năm|tuần)|tháng|năm|tuần|hôm|bữa|hồi|lần|đợt|dạo) (?:trước|nọ|ngoái|xưa|kia)"
    r"|ngày xưa|hồi (?:nhỏ|xưa|trẻ|bé|còn|tháng)|(?:\d+|mấy|vài|cả|gần|nhiều) (?:tháng|năm) (?:rồi|nay)|cách đây (?:\S+ ){0,2}(?:tháng|năm|tuần)"
    r"|có (?:một |1 )?lần|từ (?:nhỏ|lâu)|đã từng|từng bị|sợ|may là chưa|năm (?:19|20)\d\d|năm xưa|hồi (?:\S+ ){0,3}\d+ tuổi",
)
_NOW = _both(r"giờ|đang|vừa|hôm nay|sáng nay|chiều nay|trưa nay|tối nay|đêm nay|nãy|chừ|mới (?:bị|nãy|đây)")
_DENIAL = _both(r"không|ko|hông|hổng|chưa|chẳng|chả", r"khong|ko|chua|chang")
# After a negator these are the danger itself ("không cầm", "không tỉnh"), not a
# denial. "không khó thở" and "không hụt hơi" deny the trouble, not the breathing.
_DANGER_DENIED = re.compile(
    r"\s*(?!(?:\S+ ){0,2}(?:khó|hụt|ngạt|nghẹt|kho|hut|ngat|nghet) )(?:\S+ ){0,2}(?:thở|tỉnh|nói|cử động|nhúc nhích|động đậy|nhấc|di chuyển|cầm|ngừng|dừng|ngớt|dứt|hết|bớt|ngưng|dậy|đứng|ngồi|mở|phản ứng|phản hồi|đáp"
    r"|trả lời|thưa|nhớ|biết|bú|chịu|khóc|ho|kêu|nằm|ngủ|còn sức|ra (?:lời|tiếng|chữ|câu|hơi)|nổi|rõ|thành|bao giờ|từng"
    r"|tho|tinh|noi|cu dong|nhuc nhich|dong day|nhac|di chuyen|cam|ngung|dung|ngot|dut|het|bot|day|ngoi|mo|phan ung|tra loi|nho|biet|bu|chiu|khoc|keu|nam|ngu|con suc"
    r"|ra (?:loi|tieng|chu|cau|hoi)|ro|thanh)(?!\w)"
)


def told_as_harmless(text: str, start: int, end: int, *, folded: bool) -> bool:
    """Whether the words at ``[start, end)`` are denied, played down or dated back.

    - denied: the last sign in the match follows a negator in its own clause
      ("đập đầu, không nôn"), unless the negation is the danger ("không cầm");
    - played down: a word such as "nhẹ" or "hơi" inside the match or right after it;
    - dated back: an old date stands before it in its sentence with nothing
      placed now after that date, or right behind it in its clause.
    """
    matched = text[start:end]
    last_clause = re.split(r"[,;:]|(?<!\w)(?:nhưng|mà|nhung|ma)(?!\w)", matched)[-1]
    for negator in _DENIAL[folded].finditer(last_clause):
        if not _DANGER_DENIED.match(last_clause, negator.end()):
            return True
    after = " ".join(re.split(r"[,;.!?\n]", text[end:end + 25])[0].split()[:2])
    if _MINOR[folded].search(matched) or _MINOR[folded].search(after):
        return True
    sentence_start = max(text.rfind(mark, 0, start) for mark in ".?!\n") + 1
    dates = [match.end() for match in _LONG_BEFORE[folded].finditer(text, sentence_start, end)]
    if dates and not _NOW[folded].search(text, dates[-1], end):
        return True
    rest_of_clause = re.split(r"[,;:.!?\n]", text[end:end + 60])[0]
    date = _LONG_BEFORE[folded].search(rest_of_clause)
    return bool(date) and not _NOW[folded].search(rest_of_clause, 0, date.start())
