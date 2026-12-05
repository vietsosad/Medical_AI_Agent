"use client";

import Link from "next/link";
import { ChevronRight, MessageCircle } from "lucide-react";

import { SimpleAttentionStatus } from "@/components/chat/SimpleAttentionStatus";
import { esiTheme } from "@/components/clinical/nurse-simple/esi-theme";
import { continueSessionHref, sessionDetailHref, sessionMessage } from "@/components/patient/HistorySessionCard";
import { activityDateOf, formatDateTime, hasNurseDecision, sessionStatusKind } from "@/components/patient/history-model";
import { JourneyDots } from "@/components/patient/journey/JourneyDots";
import { stageOfSession } from "@/lib/care-journey";
import { cn } from "@/lib/utils";
import type { SimpleTriageSessionSummaryDTO } from "@/types/simple-triage";

import { startChatHref } from "./home-copy";

const STATUS_LABEL = {
  IN_PROGRESS: "Đang trò chuyện",
  STOPPED: "Đã dừng giữa chừng",
  AWAITING_NURSE: "Chờ điều dưỡng thẩm định",
  CONFIRMED: "Điều dưỡng đã xác nhận",
  ADJUSTED: "Điều dưỡng đã điều chỉnh mức",
} as const;

interface LastSessionCardProps {
  session: SimpleTriageSessionSummaryDTO | null;
  profileId: string | null | undefined;
  className?: string;
}

/**
 * Lần trò chuyện gần nhất của hồ sơ đang xem. Mức ESI chỉ hiện khi điều dưỡng
 * đã chốt; trước đó thẻ nói rõ là đang chờ, kèm bốn chấm hành trình.
 */
export function LastSessionCard({ session, profileId, className }: LastSessionCardProps) {
  if (!session) {
    return (
      <section aria-labelledby="last-session-title" className={cn("flex flex-col gap-4 rounded-3xl border border-border bg-card p-6", className)}>
        <h2 id="last-session-title" className="text-lg font-bold text-foreground">Lần trò chuyện gần nhất</h2>
        <div className="flex flex-1 flex-col items-start gap-2">
          <span className="flex size-12 items-center justify-center rounded-2xl bg-brand-soft text-brand">
            <MessageCircle className="size-6" aria-hidden="true" />
          </span>
          <p className="text-base leading-7 text-muted-foreground">Chưa có lần trò chuyện nào với hồ sơ này.</p>
        </div>
        <Link href={startChatHref(profileId)} className="inline-flex min-h-11 items-center gap-2 text-base font-semibold text-brand hover:text-brand-strong">
          Bắt đầu trò chuyện
          <ChevronRight className="size-4" aria-hidden="true" />
        </Link>
      </section>
    );
  }

  const kind = sessionStatusKind(session);
  const decided = hasNurseDecision(session);
  const finalEsi = decided && session.final_esi && session.final_esi >= 1 && session.final_esi <= 5 ? session.final_esi : null;
  const theme = finalEsi ? esiTheme(finalEsi) : null;
  const when = activityDateOf(session);
  const href = kind === "IN_PROGRESS" ? continueSessionHref(session.session_id) : sessionDetailHref(session);

  return (
    <section aria-labelledby="last-session-title" className={cn("flex flex-col gap-4 rounded-3xl border border-border bg-card p-6", className)}>
      <div className="flex items-center justify-between gap-4">
        <h2 id="last-session-title" className="text-lg font-bold text-foreground">Lần trò chuyện gần nhất</h2>
        {when && <span className="text-sm text-muted-foreground">{formatDateTime(when)}</span>}
      </div>
      <p className="text-base font-semibold leading-7 text-foreground">{sessionMessage(session)}</p>
      {/* Ca có dấu hiệu nguy kịch chưa được chốt: người bệnh rời màn chat vẫn
          phải thấy cảnh báo đang ở đâu -- nhất là nhánh quá hạn "gọi 115". */}
      {session.attention_required && !decided && (
        <SimpleAttentionStatus
          acknowledgedAt={session.attention_acknowledged_at}
          escalationDue={session.escalation_due}
          className="rounded-2xl border px-4"
        />
      )}
      <div className="flex flex-wrap items-center gap-2">
        {theme && finalEsi && (
          <span className={cn("inline-flex items-center rounded-full border px-2 text-sm font-bold leading-6", theme.chip)}>
            ESI {finalEsi} · {theme.label}
          </span>
        )}
        <span className="text-sm text-muted-foreground">{STATUS_LABEL[kind]}</span>
      </div>
      <JourneyDots
        stage={stageOfSession(kind)}
        complete={kind === "CONFIRMED" || kind === "ADJUSTED"}
        stopped={kind === "STOPPED"}
      />
      {session.decision_note && (
        <figure className="flex flex-col gap-1 rounded-2xl bg-muted p-4">
          <figcaption className="text-sm font-semibold text-muted-foreground">Lời dặn của điều dưỡng</figcaption>
          <blockquote className="text-sm leading-6 text-foreground">{session.decision_note}</blockquote>
        </figure>
      )}
      <Link
        href={href}
        className="mt-auto inline-flex min-h-11 items-center gap-2 text-base font-semibold text-brand transition-colors hover:text-brand-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
      >
        {kind === "IN_PROGRESS" ? "Tiếp tục trò chuyện" : "Xem lại cuộc trò chuyện"}
        <ChevronRight className="size-4" aria-hidden="true" />
      </Link>
    </section>
  );
}
