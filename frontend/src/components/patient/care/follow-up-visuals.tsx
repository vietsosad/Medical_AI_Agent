"use client";

import type { FollowUpDaySlot } from "@/lib/care-plan";
import { FOLLOW_UP_STATUS_LABEL } from "@/lib/care-plan";
import { cn } from "@/lib/utils";
import type { FollowUpStatus } from "@/types/simple-follow-up";

/**
 * Bảng màu của bốn câu trả lời, dùng chung cho khối theo dõi, lời nhắc ở màn
 * "Hôm nay" và dải 14 ngày: xanh lá đỡ hơn, trung tính như cũ, vàng nặng hơn,
 * xanh dương đã đi khám. Màu luôn đi kèm chữ, không bao giờ là kênh duy nhất.
 */
export const FOLLOW_UP_TONE: Record<
  FollowUpStatus,
  { hint: string; tile: string; selected: string; dot: string; badge: string; wave: string; path: string; speed: string }
> = {
  BETTER: {
    hint: "Bớt mệt, bớt triệu chứng",
    tile: "border-emerald-200 bg-emerald-50 text-emerald-900 hover:bg-emerald-100 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-100",
    selected: "border-emerald-500 bg-emerald-50 text-emerald-900 dark:border-emerald-500 dark:bg-emerald-950/60 dark:text-emerald-100",
    dot: "bg-emerald-500",
    badge: "bg-emerald-600",
    wave: "#6ee7b7",
    path: "M0 40 H70 Q80 30 90 40 H170 Q180 30 190 40 H270 Q280 30 290 40 H358",
    speed: "3.2s",
  },
  SAME: {
    hint: "Chưa đổi gì",
    tile: "border-border bg-card text-foreground hover:bg-muted",
    selected: "border-slate-500 bg-slate-50 text-foreground dark:border-slate-400 dark:bg-slate-800/60",
    dot: "bg-slate-400",
    badge: "bg-slate-600",
    wave: "#cbd5e1",
    path: "M0 40 H60 L70 26 L80 50 L88 40 H170 L180 26 L190 50 L198 40 H280 L290 26 L300 50 L308 40 H358",
    speed: "2.4s",
  },
  WORSE: {
    hint: "Thêm hoặc nặng triệu chứng",
    tile: "border-amber-300 bg-amber-50 text-amber-950 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100",
    selected: "border-amber-500 bg-amber-50 text-amber-950 dark:border-amber-500 dark:bg-amber-950/60 dark:text-amber-100",
    dot: "bg-amber-500",
    badge: "bg-amber-600",
    wave: "#fcd34d",
    path: "M0 40 H40 L50 8 L60 60 L70 22 L78 40 H130 L140 8 L150 60 L160 22 L168 40 H220 L230 8 L240 60 L250 22 L258 40 H358",
    speed: "1.4s",
  },
  SOUGHT_CARE: {
    hint: "Phòng khám, cấp cứu…",
    tile: "border-sky-200 bg-sky-50 text-sky-950 hover:bg-sky-100 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-100",
    selected: "border-sky-500 bg-sky-50 text-sky-950 dark:border-sky-500 dark:bg-sky-950/60 dark:text-sky-100",
    dot: "bg-sky-500",
    badge: "bg-sky-600",
    wave: "#7dd3fc",
    path: "M0 40 H80 L90 24 L100 52 L108 40 H200 L210 24 L220 52 L228 40 H358",
    speed: "2.4s",
  },
};

const RESTING_WAVE = { wave: "#5eead4", path: "M0 40 H70 L80 24 L90 54 L98 40 H180 L190 24 L200 54 L208 40 H358", speed: "2.6s" };

/**
 * Đường nhịp tim chạy ngang, đổi hình và nhịp theo câu trả lời đang chọn:
 * êm khi đỡ hơn, dồn dập khi nặng hơn. Chỉ trang trí, nên ẩn khỏi trình đọc
 * màn hình; giảm chuyển động thì đứng yên thành một nét.
 */
export function HeartTrace({ status, className }: { status: FollowUpStatus | null; className?: string }) {
  const tone = status ? FOLLOW_UP_TONE[status] : RESTING_WAVE;
  return (
    <svg viewBox="0 0 358 64" preserveAspectRatio="none" fill="none" aria-hidden="true" className={className}>
      <path
        key={status ?? "rest"}
        d={tone.path}
        pathLength={100}
        stroke={tone.wave}
        strokeWidth={3}
        strokeLinecap="round"
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
        className="care-trace"
        style={{ animationDuration: tone.speed }}
      />
    </svg>
  );
}

/** Nhịp tim nhỏ trong ô biểu tượng (lời nhắc, nút đang gửi). */
export function PulseGlyph({ className, stroke = "currentColor" }: { className?: string; stroke?: string }) {
  return (
    <svg viewBox="0 0 64 40" fill="none" aria-hidden="true" className={className}>
      <path
        d="M0 22 H18 L24 8 L31 34 L37 14 L41 22 H64"
        pathLength={100}
        stroke={stroke}
        strokeWidth={4}
        strokeLinecap="round"
        strokeLinejoin="round"
        className="care-trace"
        style={{ animationDuration: "2.2s" }}
      />
    </svg>
  );
}

function slotLabel(slot: FollowUpDaySlot): string {
  const what = slot.status ? FOLLOW_UP_STATUS_LABEL[slot.status] : "chưa cập nhật";
  return `Ngày ${slot.day}${slot.today ? " (hôm nay)" : ""}: ${what}${slot.flagged ? ", có dấu hiệu nguy hiểm" : ""}`;
}

/**
 * Dải 14 ngày theo dõi: mỗi ô một ngày, tô màu câu trả lời của ngày đó, ô
 * hôm nay có viền thở. Ô mọc lần lượt từ trái sang khi dải xuất hiện.
 */
export function FollowUpStripBar({
  slots,
  tone = "light",
  className,
}: {
  slots: readonly FollowUpDaySlot[];
  tone?: "light" | "dark";
  className?: string;
}) {
  const updated = slots.filter((slot) => slot.status).length;
  return (
    <ol
      aria-label={`Đã cập nhật ${updated} trong ${slots.length} ngày theo dõi`}
      className={cn("grid gap-1", className)}
      style={{ gridTemplateColumns: `repeat(${Math.max(slots.length, 1)}, minmax(0, 1fr))` }}
    >
      {slots.map((slot, index) => (
        <li
          key={slot.day}
          aria-label={slotLabel(slot)}
          className={cn("relative h-2.5 rounded-full", tone === "dark" ? "bg-white/15" : "bg-muted")}
        >
          {slot.status && (
            <span
              className={cn(
                "care-grow-x absolute inset-0 rounded-full",
                slot.flagged ? "bg-rose-500" : FOLLOW_UP_TONE[slot.status].dot,
              )}
              style={{ animationDelay: `${0.3 + Math.min(index, 6) * 0.05}s` }}
            />
          )}
          {slot.today && (
            <span
              className={cn(
                "care-breathe absolute -inset-[3px] rounded-full border-2",
                tone === "dark" ? "border-teal-300" : "border-brand",
              )}
            />
          )}
        </li>
      ))}
    </ol>
  );
}
