"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight } from "lucide-react";

import { FOLLOW_UP_ANCHOR } from "@/components/patient/care/follow-up-anchor";
import { FOLLOW_UP_TONE, FollowUpStripBar, PulseGlyph } from "@/components/patient/care/follow-up-visuals";
import { sessionMessage } from "@/components/patient/HistorySessionCard";
import { parseDate } from "@/components/patient/history-model";
import {
  CARE_SETTINGS,
  CARE_SETTING_LABEL,
  FOLLOW_UP_STATUSES,
  FOLLOW_UP_STATUS_LABEL,
  followUpDay,
  followUpLabel,
  followUpStrip,
} from "@/lib/care-plan";
import { DURATION, EASE_OUT } from "@/lib/motion";
import { cn } from "@/lib/utils";
import { useSimpleFollowUps, useSubmitSimpleFollowUp } from "@/queries/useSimpleTriageQueries";
import type { FollowUpCareSetting, FollowUpStatus, SimpleFollowUpOutcomeDTO } from "@/types/simple-follow-up";
import type { SimpleTriageSessionSummaryDTO } from "@/types/simple-triage";

/** Đường tới khối theo dõi của một ca, chọn sẵn câu trả lời người bệnh vừa bấm. */
export function followUpHref(sessionId: string, status?: FollowUpStatus): string {
  const query = status ? `?checkin=${status}` : "";
  return `/triage-pilot/history/${encodeURIComponent(sessionId)}${query}#${FOLLOW_UP_ANCHOR}`;
}

/** Hai câu trả lời không cần hỏi thêm: gửi ngay từ màn "Hôm nay". */
const ONE_TAP: readonly FollowUpStatus[] = ["BETTER", "SAME"];

const HINT: Record<FollowUpStatus, string> = {
  BETTER: "Gửi luôn",
  SAME: "Gửi luôn",
  WORSE: "Hỏi thêm một chút",
  SOUGHT_CARE: "Chọn nơi khám",
};

type Scene = "ask" | "worse" | "sought" | "done";

const scene = {
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: -8 },
  transition: { duration: DURATION.base, ease: EASE_OUT },
} as const;

/**
 * "Hôm nay bạn thấy thế nào?" trên màn Hôm nay: chỉ hiện với ca điều dưỡng đã
 * chốt, còn trong 14 ngày theo dõi và chưa cập nhật trong gần một ngày.
 *
 * "Đỡ hơn" và "Vẫn như cũ" gửi ngay trong một chạm (không ghi chú thì không có
 * gì để sàng lọc). "Đã đi khám" hỏi nơi khám ngay trong thẻ rồi gửi. "Nặng
 * hơn" không gửi từ đây: người bệnh cần ghi lại tình trạng mới để sàng lọc
 * lại, nên thẻ dẫn tới khối theo dõi của ca.
 */
export function FollowUpPromptCard({
  session,
  now,
  onAnswered,
  className,
}: {
  session: SimpleTriageSessionSummaryDTO;
  now: number;
  /** Gửi xong: màn cha giữ thẻ lại để người bệnh thấy lời cảm ơn. */
  onAnswered?: (sessionId: string) => void;
  className?: string;
}) {
  const sessionId = session.session_id;
  const day = followUpDay(session, now);
  const closesAt = parseDate(session.follow_up_closes_at);
  const listQuery = useSimpleFollowUps(sessionId);
  const submit = useSubmitSimpleFollowUp(sessionId);
  const [view, setView] = useState<Scene>("ask");
  const [sent, setSent] = useState<{ status: FollowUpStatus; setting: FollowUpCareSetting | null } | null>(null);
  const [result, setResult] = useState<SimpleFollowUpOutcomeDTO | null>(null);
  const pendingKey = useRef<string | null>(null);

  const slots = closesAt && day ? followUpStrip(listQuery.data?.follow_ups ?? [], closesAt, day.total, now) : [];

  const send = async (status: FollowUpStatus, setting: FollowUpCareSetting | null = null) => {
    pendingKey.current ??= crypto.randomUUID();
    setSent({ status, setting });
    try {
      const outcome = await submit.mutateAsync({
        status,
        care_setting: setting,
        note: null,
        client_message_id: pendingKey.current,
      });
      pendingKey.current = null;
      setResult(outcome);
      setView("done");
      onAnswered?.(sessionId);
    } catch {
      // Lỗi hiện trong thẻ; khóa được giữ để bấm lại không ghi hai lần.
    }
  };

  const pick = (status: FollowUpStatus) => {
    if (ONE_TAP.includes(status)) void send(status);
    else setView(status === "WORSE" ? "worse" : "sought");
  };

  const doneTone = sent ? FOLLOW_UP_TONE[sent.status] : FOLLOW_UP_TONE.SAME;

  return (
    <section
      aria-labelledby="follow-up-prompt-title"
      aria-busy={submit.isPending}
      className={cn(
        "flex flex-col gap-4 rounded-3xl border bg-card p-4 transition-colors duration-[280ms] sm:p-6",
        view === "worse" ? "border-amber-300 dark:border-amber-800" : "border-brand-edge",
        className,
      )}
    >
      <div className="flex items-center gap-4">
        <span
          aria-hidden="true"
          className="care-breathe flex size-14 shrink-0 items-center justify-center rounded-2xl bg-brand-soft text-brand"
        >
          <PulseGlyph className="h-7 w-10" />
        </span>
        <div className="flex min-w-0 flex-col gap-1">
          <h2 id="follow-up-prompt-title" className="text-lg leading-6 font-extrabold text-foreground">
            {view === "done" ? "Cảm ơn, đã ghi nhận" : "Hôm nay bạn thấy thế nào?"}
          </h2>
          <p className="line-clamp-2 text-sm leading-6 text-muted-foreground">
            Sau lần khai báo “{sessionMessage(session)}”
          </p>
        </div>
      </div>

      {slots.length > 0 && day && (
        <div className="flex flex-col gap-2">
          <div className="flex justify-between text-sm font-semibold text-muted-foreground">
            <span>Theo dõi {day.total} ngày</span>
            <span className="font-extrabold text-brand">
              Ngày {day.day}/{day.total}
            </span>
          </div>
          <FollowUpStripBar slots={slots} />
        </div>
      )}

      <AnimatePresence mode="wait" initial={false}>
        {view === "ask" && (
          <motion.div key="ask" {...scene} className="flex flex-col gap-2">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {FOLLOW_UP_STATUSES.map((status, index) => {
                const busy = submit.isPending && sent?.status === status;
                return (
                  <button
                    key={status}
                    type="button"
                    onClick={() => pick(status)}
                    disabled={submit.isPending}
                    aria-describedby={`follow-up-prompt-hint-${status}`}
                    className={cn(
                      "care-rise flex min-h-16 flex-col items-start justify-center gap-0.5 rounded-2xl border px-3 py-2 text-left transition duration-[180ms] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-2 focus-visible:ring-offset-background enabled:hover:-translate-y-0.5 enabled:active:scale-[0.97] disabled:opacity-70 motion-reduce:enabled:hover:translate-y-0 motion-reduce:enabled:active:scale-100",
                      FOLLOW_UP_TONE[status].tile,
                    )}
                    style={{ animationDelay: `${0.2 + index * 0.05}s` }}
                  >
                    <span className="text-base leading-6 font-bold">{FOLLOW_UP_STATUS_LABEL[status]}</span>
                    <span id={`follow-up-prompt-hint-${status}`} className="flex items-center gap-1 text-xs font-semibold opacity-80">
                      {busy ? (
                        <>
                          <PulseGlyph className="h-3 w-5" />
                          Đang gửi…
                        </>
                      ) : (
                        HINT[status]
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
            {submit.isError && (
              <p role="alert" className="text-sm font-semibold text-rose-700 dark:text-rose-300">
                Chưa gửi được. Bấm lại để thử lần nữa.
              </p>
            )}
          </motion.div>
        )}

        {view === "worse" && (
          <motion.div
            key="worse"
            {...scene}
            className="flex flex-col gap-3 rounded-2xl border border-amber-300 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-950/40"
          >
            <strong className="text-base leading-6 text-amber-950 dark:text-amber-100">Nặng hơn thì nên khai báo lại</strong>
            <span className="text-sm leading-6 text-amber-950 dark:text-amber-100">
              Mức ưu tiên cũ chốt theo mô tả hôm trước. Ghi lại tình trạng mới để điều dưỡng xem.
            </span>
            <div className="grid grid-cols-[1fr_auto] gap-2">
              <Link
                href={followUpHref(sessionId, "WORSE")}
                className="group inline-flex min-h-12 items-center justify-center gap-2 rounded-xl bg-brand px-4 text-base font-bold text-brand-foreground transition duration-[180ms] hover:bg-brand-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-2 focus-visible:ring-offset-background active:scale-[0.97] motion-reduce:active:scale-100"
              >
                Ghi lại tình trạng
                <ArrowRight className="care-nudge size-4" aria-hidden="true" />
              </Link>
              <button
                type="button"
                onClick={() => setView("ask")}
                className="min-h-12 rounded-xl border border-amber-300 bg-card px-4 text-sm font-bold text-amber-950 transition-colors duration-[180ms] hover:bg-amber-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand dark:border-amber-800 dark:text-amber-100 dark:hover:bg-amber-950/60"
              >
                Chọn lại
              </button>
            </div>
          </motion.div>
        )}

        {view === "sought" && (
          <motion.div
            key="sought"
            {...scene}
            role="group"
            aria-labelledby="follow-up-prompt-where"
            className="flex flex-col gap-3 rounded-2xl border border-sky-200 bg-sky-50 p-4 dark:border-sky-900 dark:bg-sky-950/40"
          >
            <strong id="follow-up-prompt-where" className="text-base leading-6 text-sky-950 dark:text-sky-100">
              Bạn đã khám ở đâu?
            </strong>
            <div className="grid grid-cols-3 gap-2">
              {CARE_SETTINGS.map((setting, index) => (
                <button
                  key={setting}
                  type="button"
                  onClick={() => void send("SOUGHT_CARE", setting)}
                  disabled={submit.isPending}
                  className="care-rise min-h-12 rounded-xl border border-sky-300 bg-card px-2 text-sm font-bold text-sky-900 transition duration-[180ms] hover:bg-sky-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand enabled:active:scale-[0.97] disabled:opacity-70 dark:border-sky-800 dark:text-sky-100 dark:hover:bg-sky-950/60 motion-reduce:enabled:active:scale-100"
                  style={{ animationDelay: `${index * 0.05}s` }}
                >
                  {submit.isPending && sent?.setting === setting ? "Đang gửi…" : CARE_SETTING_LABEL[setting]}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setView("ask")}
              className="min-h-11 self-start rounded-xl px-2 text-sm font-semibold text-sky-900 underline underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand dark:text-sky-100"
            >
              Chọn lại
            </button>
            {submit.isError && (
              <p role="alert" className="text-sm font-semibold text-rose-700 dark:text-rose-300">
                Chưa gửi được. Bấm lại để thử lần nữa.
              </p>
            )}
          </motion.div>
        )}

        {view === "done" && sent && (
          <motion.div
            key="done"
            {...scene}
            role="status"
            className={cn("flex items-center gap-4 rounded-2xl border p-4", doneTone.tile)}
          >
            <span aria-hidden="true" className={cn("care-pop flex size-11 shrink-0 items-center justify-center rounded-full text-white", doneTone.badge)}>
              <svg viewBox="0 0 24 24" fill="none" className="size-6">
                <path
                  d="M20 6 9 17l-5-5"
                  stroke="currentColor"
                  strokeWidth={3}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  pathLength={100}
                  className="care-draw"
                  style={{ animationDelay: "0.2s", animationDuration: "0.42s" }}
                />
              </svg>
            </span>
            <span className="flex flex-col gap-1">
              <strong className="text-base leading-6">Đã ghi “{followUpLabel(sent.status, sent.setting)}”</strong>
              <span className="text-sm leading-6 opacity-90">
                {result?.next_step === "CONTINUE_PLAN" || !result
                  ? "Điều dưỡng thấy ngay. Mai mình hỏi lại nhé."
                  : "Mở ca để xem việc nên làm tiếp."}
              </span>
              <Link
                href={followUpHref(sessionId)}
                className="inline-flex min-h-11 items-center gap-1 self-start text-sm font-bold underline underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
              >
                Thêm ghi chú
              </Link>
            </span>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}
