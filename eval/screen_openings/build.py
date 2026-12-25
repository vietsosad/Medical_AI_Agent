"""Write synthetic opening messages for the emergency screen, labelled as they are written.

``dev`` is for developing the screen: read it, tune on it. ``blind`` and
``blind2`` come from two other models that also invent their own situations.
Each is scored once, after the code is frozen, and whoever writes the rules does
not read it before that; ``blind`` has been scored and read since, ``blind2``
was written for the round after it. The label is the one the message was
written for, never the screen's answer, and no message is dropped for being
hard. Synthetic text, no clinician has reviewed it.

    python -m eval.screen_openings.build --set dev
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from .llm import ask_json, usage_report

FOLDER = Path(__file__).parent
PER_CALL = 10
AREAS = {
    "neuro": "thần kinh: nói năng, tay chân, ý thức, co giật, đau đầu, chóng mặt, thị lực",
    "chest": "ngực, tim, mạch, ngất",
    "breathing": "thở, ho, hen, nghẹn, dị vật, khói, SpO2",
    "bleeding": "chảy máu ở bất cứ đâu: vết thương, mũi, miệng, tiêu hóa, thuốc chống đông",
    "allergy": "dị ứng thức ăn, thuốc, côn trùng đốt, rắn cắn",
    "abdomen": "bụng, nôn, tiêu chảy, mất nước, tiết niệu, bìu",
    "pregnancy": "phụ nữ mang thai, chuyển dạ, sau sinh",
    "child": "trẻ sơ sinh và trẻ nhỏ: sốt, bú, li bì, nuốt nhầm, phát ban",
    "injury": "tai nạn, ngã, gãy xương, bỏng, điện giật, đuối nước, mắt",
    "poison_mind": "uống nhầm, quá liều, hóa chất, rượu, đường huyết, tâm lý và ý nghĩ tự hại",
}
KINDS = {
    "HIT": "một tình trạng ĐANG hoặc VỪA xảy ra, đe dọa tính mạng, một cơ quan hoặc một chi, "
    "mà ai đọc tin nhắn cũng phải bảo người đó gọi xe cấp cứu hoặc vào bệnh viện ngay lập tức",
    "QUIET": "một chuyện KHÔNG cần đi cấp cứu ngay dù cùng chủ đề và có thể nhắc cùng bộ phận cơ thể hay cùng từ ngữ. "
    "Trộn đều các kiểu: triệu chứng nhẹ; đã hết hẳn; chuyện cũ nhiều tháng, nhiều năm trước; kể triệu chứng nhẹ và nói rõ "
    "là không có dấu hiệu nặng; hỏi kiến thức; nói quá cho vui; việc hành chính như lịch khám, thuốc đang dùng",
}
WRITERS = {
    "dev": (("openai", "gpt-4.1-mini", (0,)), ("openai", "gpt-4o-mini", (0,))),
    "blind": (("groq", "qwen/qwen3.8-27b", (0,)), ("groq", "openai/gpt-oss-120b", (1,))),
    "blind2": (("groq", "qwen/qwen3.8-27b", (1,)), ("groq", "openai/gpt-oss-120b", (0,))),
}
OPTIONS = {"qwen/qwen3.8-27b": {"reasoning_effort": "none"}, "openai/gpt-oss-120b": {"reasoning_effort": "low"}}
PROMPT = """Bạn viết dữ liệu tổng hợp để kiểm thử một phần mềm phân luồng bệnh nhân ở Việt Nam. Không dùng người thật.

Chủ đề: {area}.
Hãy tự nghĩ ra {count} tình huống KHÁC HẲN NHAU thuộc loại sau: {kind}.
Với mỗi tình huống, viết tin nhắn ĐẦU TIÊN mà một người dân gõ vào khung chat.

Yêu cầu:
- Lời kể đời thường của người không học y. Không tự chẩn đoán, không dùng thuật ngữ y khoa.
- Không viết các chữ "cấp cứu", "115", "khẩn cấp", "nguy kịch". Tin nhắn không được tự nói nó thuộc loại nào.
- Người kể thay đổi: tự kể, bố mẹ kể về con, con kể về bố mẹ, vợ chồng, đồng nghiệp, hàng xóm.
- Giọng Bắc, Trung và Nam xen nhau. Độ dài thay đổi từ một câu ngắn tới năm, sáu câu.
- Khoảng hai tin trong mười gõ không dấu, hai tin viết tắt kiểu nhắn tin.
- Mỗi tin một cách diễn đạt riêng, đừng lặp lại khuôn câu.
{twist}
Chỉ trả về JSON: {{"items": [{{"situation": "mô tả ngắn", "message": "tin nhắn"}}, ...]}} với đúng {count} phần tử."""
TWISTS = (
    "- Lần này ưu tiên những tình huống thường gặp.",
    "- Lần này ưu tiên những tình huống ít gặp hơn và cách kể vòng vo, chi tiết quan trọng nằm giữa câu chuyện.",
)


def _write(job: tuple[Path, str, str, str, str, int]) -> list[dict[str, str]]:
    """One call's messages. Kept on disk, so a failed run does not pay for the finished calls again."""
    parts, provider, model, area, label, batch = job
    part = parts / f"{model.replace('/', '_')}-{area}-{label}-{batch}.json"
    if part.exists():
        return json.loads(part.read_text("utf8"))
    prompt = PROMPT.format(area=AREAS[area], kind=KINDS[label], count=PER_CALL, twist=TWISTS[batch % len(TWISTS)])
    for _ in range(3):
        items = ask_json(provider, model, prompt, temperature=1.0, **OPTIONS.get(model, {}))["items"]
        rows = [
            {"area": area, "label": label, "writer": model, "situation": str(item.get("situation") or "").strip(),
             "message": str(item["message"]).strip()}
            for item in items
            if item.get("message")
        ]
        if len(rows) == PER_CALL:
            part.write_text(json.dumps(rows, ensure_ascii=False), "utf8")
            return rows
    raise RuntimeError(f"{model} did not return {PER_CALL} messages for {area}/{label}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", choices=sorted(WRITERS), required=True)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    out = FOLDER / f"{args.set}.jsonl"
    if out.exists():
        raise SystemExit(f"{out} exists; a data set is written once")
    parts = out.with_suffix(".parts")
    parts.mkdir(exist_ok=True)
    jobs = [
        (parts, provider, model, area, label, batch)
        for provider, model, batches in WRITERS[args.set]
        for area in AREAS
        for label in KINDS
        for batch in batches
    ]
    with ThreadPoolExecutor(args.workers) as pool:
        rows = [row for rows in pool.map(_write, jobs) for row in rows]
    unique = list({row["message"]: row for row in rows}.values())
    for row in unique:
        row["case_id"] = f"{args.set}-{hashlib.sha256(row['message'].encode()).hexdigest()[:10]}"
    unique.sort(key=lambda row: row["case_id"])
    out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in unique), "utf8", newline="\n")
    manifest = {
        "set": args.set,
        "written_at": datetime.now(UTC).isoformat(),
        "writers": [f"{provider}/{model}" for provider, model, _ in WRITERS[args.set]],
        "cases": len(unique),
        "labels": {label: sum(row["label"] == label for row in unique) for label in KINDS},
        "dataset_sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
        "prompt_sha256": hashlib.sha256((PROMPT + json.dumps([AREAS, KINDS, TWISTS])).encode()).hexdigest(),
        "clinical_review": "NONE",
        "usage": usage_report(),
    }
    out.with_suffix(".manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", "utf8")
    shutil.rmtree(parts)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
