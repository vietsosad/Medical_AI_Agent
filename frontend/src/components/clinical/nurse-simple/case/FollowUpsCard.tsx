"use client";

import { AnimatePresence, motion } from "framer-motion";
import { Activity, TriangleAlert } from "lucide-react";

import { riseIn, useInitialIds } from "@/components/clinical/nurse-simple/case/case-motion";
import { FOLLOW_UP_TONE } from "@/components/patient/care/follow-up-visuals";
import { useMinuteClock } from "@/components/patient/care/use-minute-clock";
import { formatDateTime, parseDate } from "@/components/patient/history-model";
import { FOLLOW_UP_STATUS_LABEL, followUpLabel } from "@/lib/care-plan";
import { DURATION, EASE_OUT } from "@/lib/motion";
import { cn } from "@/lib/utils";
import type { FollowUpStatus, SimpleFollowUpDTO } from "@/types/simple-follow-up";

const DAY_MS = 24 * 60 * 60 * 1000;

/** Làn trên biểu đồ: nặng hơn ở trên cùng, nơi mắt điều dưỡng chạm tới trước. */
const LANE_Y: Record<FollowUpStatus, number> = { WORSE: 15, SAME: 50, SOUGHT_CARE: 50, BETTER: 85 };

/** "06/12": ghép tay, vì dấu ngăn của locale vi-VN khác nhau giữa các trình duyệt ("06-12"). */
function dayMonth(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(date.getDate())}/${pad(date.getMonth() + 1)}`;
}

interface Point {
  id: string;
  x: number;
  y: number;
  status: FollowUpStatus;
  flagged: boolean;
}

/**
 * Diễn biến 14 ngày: mỗi lượt là một chấm theo thời điểm gửi, nối theo thứ tự
 * thời gian. Chấm đỏ có vòng lan là lượt trúng sàng lọc cấp cứu; hình thoi là
 * "đã đi khám". Phần sau vạch "Hôm nay" là những ngày còn lại của cửa sổ.
 */
function TrendChart({
  followUps,
  closesAt,
  windowDays,
  fresh,
}: {
  followUps: readonly SimpleFollowUpDTO[];
  closesAt: Date | null;
  windowDays: number;
  fresh: ReadonlySet<string>;
}) {
  const now = useMinuteClock();
  const times = followUps.map((item) => parseDate(item.created_at)?.getTime()).filter((t): t is number => t !== undefined);
  const end = closesAt?.getTime() ?? (times.length ? Math.min(...times) + windowDays * DAY_MS : 0);
  const start = end - windowDays * DAY_MS;
  if (!end) return null;
  const span = end - start;
  const clamp = (value: number) => Math.min(100, Math.max(0, value));

  const points: Point[] = [...followUps]
    .map((item) => ({ item, at: parseDate(item.created_at)?.getTime() }))
    .filter((entry): entry is { item: SimpleFollowUpDTO; at: number } => entry.at !== undefined)
    .sort((a, b) => a.at - b.at)
    .map(({ item, at }) => ({
      id: item.id,
      x: clamp(((at - start) / span) * 100),
      y: LANE_Y[item.status],
      status: item.status,
      flagged: item.flagged,
    }));
  const path = points.map((point, index) => `${index ? "L" : "M"} ${point.x} ${point.y}`).join(" ");
  const today = now ? clamp(((now - start) / span) * 100) : null;
  const worst = points.filter((point) => point.flagged).length;

  return (
    <figure className="flex flex-col gap-2">
      <div
        role="img"
        aria-label={`Diễn biến ${points.length} lượt trong ${windowDays} ngày theo dõi${worst ? `, ${worst} lượt có dấu hiệu nguy hiểm` : ""}.`}
        className="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-2"
      >
        <div aria-hidden="true" className="flex h-40 flex-col justify-between py-3 text-right text-sm font-semibold text-muted-foreground">
          <span>Nặng hơn</span>
          <span>Như cũ</span>
          <span>Đỡ hơn</span>
        </div>
        <div aria-hidden="true" className="relative h-40 overflow-visible rounded-xl">
          {today !== null && (
            <span
              className="absolute inset-y-0 right-0 rounded-r-xl bg-muted/50"
              style={{ left: `${today}%` }}
            />
          )}
          {[15, 50, 85].map((y) => (
            <span key={y} className="absolute inset-x-0 border-t border-dashed border-border" style={{ top: `${y}%` }} />
          ))}
          {today !== null && (
            <span className="absolute inset-y-0 border-l-2 border-dashed border-brand" style={{ left: `${today}%` }} />
          )}
          {/* Hình kéo giãn theo bề ngang thẻ, nên đường nối hiện dần bằng màn mở
              (care-wipe); có lượt mới thì dựng lại để vẽ lại từ đầu. */}
          {points.length > 1 && (
            <svg
              key={points.length}
              viewBox="0 0 100 100"
              preserveAspectRatio="none"
              className="care-wipe absolute inset-0 size-full overflow-visible"
              style={{ animationDelay: "0.2s", animationDuration: "0.7s" }}
            >
              <path
                d={path}
                fill="none"
                stroke="var(--muted-foreground)"
                strokeWidth={2.5}
                strokeLinecap="round"
                strokeLinejoin="round"
                vectorEffect="non-scaling-stroke"
              />
            </svg>
          )}
          {points.map((point, index) => (
            <span
              key={point.id}
              className="absolute size-4 -translate-x-1/2 -translate-y-1/2"
              style={{ left: `${point.x}%`, top: `${point.y}%` }}
            >
              {point.flagged && <span className="care-ripple bg-rose-400/60" />}
              <span
                className={cn(
                  "care-pop absolute inset-0 border-2 border-card",
                  point.status === "SOUGHT_CARE" ? "rotate-45 rounded-[3px]" : "rounded-full",
                  point.flagged ? "bg-rose-600" : FOLLOW_UP_TONE[point.status].dot,
                )}
                style={{ animationDelay: `${fresh.has(point.id) ? 0.2 : 0.3 + Math.min(index, 6) * 0.08}s` }}
              />
            </span>
          ))}
        </div>
      </div>
      <figcaption className="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-2 text-xs font-semibold text-muted-foreground">
        <span />
        <span className="relative flex justify-between">
          <span>{dayMonth(new Date(start))}</span>
          {today !== null && today > 12 && today < 88 && (
            <span className="absolute -translate-x-1/2 font-bold text-brand" style={{ left: `${today}%` }}>
              Hôm nay
            </span>
          )}
          <span>{dayMonth(new Date(end))} · đóng</span>
        </span>
      </figcaption>
    </figure>
  );
}

/**
 * "Theo dõi sau bàn giao": người bệnh cho biết họ thế nào sau khi ca đã đóng.
 * Chỉ để đọc. Biểu đồ 14 ngày cho thấy hướng đi; lượt có ghi chú trúng bộ sàng
 * lọc cấp cứu được viền đỏ (người bệnh đã được hiện hướng dẫn gọi 115 ngay lúc
 * gửi). Lượt tới trong lúc đang mở ca trượt vào với nhãn "Mới". Mức ESI đã chốt
 * không đổi.
 */
export function FollowUpsCard({
  followUps,
  closesAt = null,
  windowDays = 14,
  delay = 0,
}: {
  followUps: SimpleFollowUpDTO[];
  closesAt?: string | null;
  windowDays?: number;
  delay?: number;
}) {
  const initial = useInitialIds(followUps.map((item) => item.id));
  if (followUps.length === 0) return null;
  const flaggedCount = followUps.filter((item) => item.flagged).length;
  const fresh = new Set(followUps.filter((item) => !initial.has(item.id)).map((item) => item.id));

  return (
    <motion.section
      {...riseIn(delay)}
      aria-labelledby="case-follow-ups-title"
      className="flex flex-col gap-4 rounded-2xl border border-border bg-card p-4 shadow-xs sm:p-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="case-follow-ups-title" className="flex items-center gap-2 text-base font-bold text-foreground">
          <Activity className="size-5 shrink-0 text-brand" aria-hidden="true" />
          Theo dõi sau bàn giao
          <span className="text-sm font-semibold text-muted-foreground">· {followUps.length} lượt</span>
        </h2>
        <span className="flex items-center gap-2 rounded-full border border-brand-edge bg-brand-soft px-3 py-1 text-xs font-bold text-brand-ink">
          <span aria-hidden="true" className="relative size-2">
            <span className="care-ripple bg-brand/50" />
            <span className="absolute inset-0 rounded-full bg-brand" />
          </span>
          Tự cập nhật
        </span>
      </div>
      <p
        className={cn(
          "text-sm leading-6",
          flaggedCount > 0 ? "font-bold text-rose-800 dark:text-rose-200" : "text-muted-foreground",
        )}
      >
        {flaggedCount > 0
          ? `${flaggedCount} lượt có dấu hiệu nguy hiểm trong ghi chú. Người bệnh đã được hướng dẫn gọi 115 và sàng lọc lại.`
          : "Người bệnh tự cập nhật sau khi ca đóng. Mức ưu tiên đã chốt không thay đổi."}
      </p>

      <TrendChart followUps={followUps} closesAt={parseDate(closesAt)} windowDays={windowDays} fresh={fresh} />

      <ul aria-label="Chú giải" className="flex flex-wrap gap-x-4 gap-y-1 text-xs font-semibold text-muted-foreground">
        {(["BETTER", "SAME", "WORSE"] as const).map((status) => (
          <li key={status} className="flex items-center gap-1.5">
            <span aria-hidden="true" className={cn("size-2.5 rounded-full", FOLLOW_UP_TONE[status].dot)} />
            {FOLLOW_UP_STATUS_LABEL[status]}
          </li>
        ))}
        <li className="flex items-center gap-1.5">
          <span aria-hidden="true" className={cn("size-2.5 rotate-45 rounded-[2px]", FOLLOW_UP_TONE.SOUGHT_CARE.dot)} />
          Đã đi khám
        </li>
        <li className="flex items-center gap-1.5">
          <span aria-hidden="true" className="size-2.5 rounded-full bg-rose-600" />
          Dấu hiệu nguy hiểm
        </li>
      </ul>

      <ol className="flex flex-col gap-2">
        <AnimatePresence initial={false}>
          {followUps.map((item) => {
            const at = parseDate(item.created_at);
            const isNew = fresh.has(item.id);
            return (
              <motion.li
                key={item.id}
                layout="position"
                initial={{ opacity: 0, y: -16 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: DURATION.gentle, ease: EASE_OUT }}
                className={cn(
                  "flex flex-col gap-1 rounded-xl border px-4 py-2",
                  item.flagged
                    ? "border-2 border-rose-400 bg-rose-50 dark:border-rose-700 dark:bg-rose-950/40"
                    : "border-border bg-background",
                  isNew && item.flagged && "care-flash",
                )}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span
                    className={cn(
                      "flex items-center gap-2 text-base font-bold",
                      item.flagged ? "text-rose-900 dark:text-rose-100" : "text-foreground",
                    )}
                  >
                    {item.flagged ? (
                      <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />
                    ) : (
                      <span aria-hidden="true" className={cn("size-2.5 rounded-full", FOLLOW_UP_TONE[item.status].dot)} />
                    )}
                    {followUpLabel(item.status, item.care_setting)}
                    {item.flagged && item.safety_label ? ` · ${item.safety_label}` : ""}
                    {isNew && (
                      <span
                        className={cn(
                          "care-pop rounded-full px-2 py-0.5 text-xs font-extrabold text-white",
                          item.flagged ? "bg-rose-600" : "bg-brand",
                        )}
                      >
                        MỚI
                      </span>
                    )}
                  </span>
                  {at && <span className="text-sm text-muted-foreground">{formatDateTime(at)}</span>}
                </div>
                {item.note ? (
                  <p className="text-sm leading-6 text-foreground">“{item.note}”</p>
                ) : (
                  <p className="text-sm text-muted-foreground">Không có ghi chú</p>
                )}
              </motion.li>
            );
          })}
        </AnimatePresence>
      </ol>
    </motion.section>
  );
}
