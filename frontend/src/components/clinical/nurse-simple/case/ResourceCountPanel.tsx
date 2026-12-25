"use client";

import { useId } from "react";
import { motion } from "framer-motion";
import { ChevronDown, Loader2 } from "lucide-react";

import { cn } from "@/lib/utils";
import { useEnterSimpleResourceCount } from "@/queries/useSimpleNurseQueries";

/**
 * Số nguồn lực dự kiến của ca (điểm quyết định D của ESI): dữ kiện duy nhất mà
 * người bệnh không trả lời được và AI không được tự điền. Điều dưỡng chọn là
 * máy chủ xét lại đúng các tiêu chí của ca và trả về một đề xuất đã kiểm chứng;
 * chốt mức nào vẫn là bước riêng ở biểu mẫu bên dưới.
 *
 * Mỗi lựa chọn là một nút bấm gửi đi ngay, không phải ô chọn: chọn nhầm thì bấm
 * lựa chọn khác, lần nhập trước vẫn còn trong lịch sử của ca.
 */

const CHOICES = [
  { count: 0, label: "Không cần" },
  { count: 1, label: "1 loại" },
  { count: 2, label: "Từ 2 loại" },
] as const;

/** Quy ước đếm nguồn lực của ESI, cùng danh sách với `RESOURCE_COUNT_ESTIMATION_SYSTEM_PROMPT` ở backend. */
const COUNTED =
  "xét nghiệm máu hoặc nước tiểu; điện tim; chẩn đoán hình ảnh; truyền dịch; thuốc tiêm hoặc khí dung; hội chẩn chuyên khoa; thủ thuật đơn giản như khâu vết thương. Thủ thuật phức tạp như an thần tính là 2.";
const NOT_COUNTED =
  "hỏi bệnh và khám; xét nghiệm nhanh tại giường; thuốc uống; tiêm phòng uốn ván; kê lại đơn; rửa và thay băng đơn giản; nẹp, nạng, băng treo tay.";

export function ResourceCountPanel({
  sessionId,
  caseVersion,
  value,
  onError,
}: {
  sessionId: string;
  caseVersion: number;
  /** Số đã nhập lần trước; `null` khi chưa ai nhập. */
  value: number | null;
  onError?: (error: Error) => void;
}) {
  const entry = useEnterSimpleResourceCount(sessionId);
  const hintId = useId();
  const sending = entry.isPending ? entry.variables?.resource_count : undefined;
  // "Từ 2 loại" gộp mọi số từ 2 trở lên, đúng như tiêu chí ESI 3 (≥ 2).
  const chosen = value === null ? null : Math.min(value, 2);

  return (
    <fieldset aria-describedby={hintId} disabled={entry.isPending}>
      <legend className="text-sm font-bold text-foreground">Số nguồn lực ca này sẽ cần</legend>
      <p id={hintId} className="mt-2 text-sm leading-6 text-muted-foreground">
        {value === null
          ? "Ca chỉ còn thiếu số này để tính mức ESI. Mỗi loại đếm một lần."
          : "Đã tính vào đề xuất ở trên. Chọn lại nếu cần sửa."}
      </p>
      <div className="mt-4 grid grid-cols-3 gap-2">
        {CHOICES.map(({ count, label }) => {
          const selected = chosen === count;
          return (
            <motion.button
              key={count}
              type="button"
              whileTap={{ scale: 0.97 }}
              aria-pressed={selected}
              onClick={() => {
                if (!selected) entry.mutate({ version: caseVersion, resource_count: count }, { onError });
              }}
              className={cn(
                "flex min-h-12 items-center justify-center gap-2 rounded-xl border px-2 text-sm font-bold transition-colors",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-2 focus-visible:ring-offset-card",
                "disabled:cursor-wait",
                selected ? "border-brand bg-brand-soft text-brand-ink" : "border-border text-foreground hover:bg-muted",
              )}
            >
              {sending === count && (
                <Loader2 className="size-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
              )}
              {label}
            </motion.button>
          );
        })}
      </div>
      <details className="group mt-2 text-sm leading-6">
        <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-xl font-semibold text-brand-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand [&::-webkit-details-marker]:hidden">
          <ChevronDown className="size-4 transition-transform group-open:rotate-180" aria-hidden="true" />
          Cách đếm nguồn lực
        </summary>
        <dl className="flex flex-col gap-2 text-muted-foreground">
          <div>
            <dt className="inline font-bold text-foreground">Tính: </dt>
            <dd className="inline">{COUNTED}</dd>
          </div>
          <div>
            <dt className="inline font-bold text-foreground">Không tính: </dt>
            <dd className="inline">{NOT_COUNTED}</dd>
          </div>
        </dl>
      </details>
    </fieldset>
  );
}
