import { Check } from "lucide-react";

import { formatClock, parseDate } from "@/components/patient/history-model";
import { BreathingCard } from "@/components/patient/wayfinding/BreathingCard";
import { HandOffStrip } from "@/components/patient/wayfinding/HandOffStrip";
import { cn } from "@/lib/utils";
import type { SimpleTriageSessionSummaryDTO } from "@/types/simple-triage";

type StepState = "done" | "current" | "todo";

interface TimelineStep {
  key: string;
  title: string;
  detail: string;
  time: string | null;
  state: StepState;
}

function stepsOf(session: Pick<SimpleTriageSessionSummaryDTO, "review_status" | "completed_at">): TimelineStep[] {
  const claimed = session.review_status === "ASSIGNED";
  const sentAt = parseDate(session.completed_at);
  return [
    {
      key: "sent",
      title: "Đã gửi hồ sơ",
      detail: "Những gì bạn kể và phiếu khám đã tới phòng điều dưỡng.",
      time: sentAt ? formatClock(sentAt) : null,
      state: "done",
    },
    {
      key: "claimed",
      title: claimed ? "Điều dưỡng đã nhận ca" : "Chờ điều dưỡng nhận ca",
      detail: claimed ? "Đã có điều dưỡng phụ trách ca của bạn." : "Ca của bạn đang trong hàng chờ, xếp theo mức độ khẩn.",
      time: null,
      state: claimed ? "done" : "current",
    },
    {
      key: "reviewing",
      title: "Đang thẩm định",
      detail: "Điều dưỡng đối chiếu những gì bạn kể với tiêu chí phân loại.",
      time: null,
      state: claimed ? "current" : "todo",
    },
    {
      key: "result",
      title: "Có kết quả",
      detail: "Mức ưu tiên và lời dặn sẽ chờ bạn ở quầy kết quả.",
      time: null,
      state: "todo",
    },
  ];
}

/**
 * Phòng điều dưỡng: ca đã gửi nhưng chưa có quyết định. Trên cùng là hồ sơ
 * trượt từ trợ lý sang điều dưỡng; dưới là bốn bước của việc thẩm định, bước
 * đang chờ có vòng loang hổ phách. Trang tự cập nhật khi điều dưỡng nhận ca
 * hoặc chốt mức (kênh realtime).
 *
 * Ca không khẩn có thêm bài thở ngắn trong lúc chờ. Ca ESI 1/2 (`urgent`) thì
 * không: việc của người bệnh lúc đó là gọi 115, nút gọi đã có ở thẻ kết quả.
 */
export function ReviewTimeline({
  session,
  urgent = false,
}: {
  session: Pick<SimpleTriageSessionSummaryDTO, "review_status" | "completed_at">;
  urgent?: boolean;
}) {
  const steps = stepsOf(session);
  return (
    <div className="flex flex-col gap-4">
      <section
        aria-labelledby="review-timeline-title"
        className="flex flex-col gap-6 rounded-3xl border border-border bg-card p-4 sm:p-6"
      >
        <h3 id="review-timeline-title" className="text-base font-bold leading-7 text-foreground">
          Đang chờ điều dưỡng xác nhận
        </h3>
        <HandOffStrip />
        <ol className="flex flex-col" aria-live="polite">
          {steps.map((step, index) => {
            const next = steps[index + 1];
            return (
              <li key={step.key} aria-current={step.state === "current" ? "step" : undefined} className="flex gap-4">
                <span className="flex w-7 shrink-0 flex-col items-center">
                  <StepDot state={step.state} />
                  {next && (
                    <span
                      aria-hidden="true"
                      className={cn(
                        "min-h-4 w-0.5 flex-1 transition-colors duration-500",
                        next.state === "done" ? "bg-brand" : "bg-border",
                      )}
                    />
                  )}
                </span>
                <span className={cn("flex min-w-0 flex-1 flex-col", next && "pb-4")}>
                  <span className="flex items-baseline justify-between gap-2">
                    <span
                      className={cn(
                        "text-base font-bold leading-6",
                        step.state === "todo" ? "text-muted-foreground" : "text-foreground",
                      )}
                    >
                      {step.title}
                    </span>
                    {step.time && <span className="text-sm text-muted-foreground">{step.time}</span>}
                  </span>
                  <span className="text-sm leading-5 text-muted-foreground">{step.detail}</span>
                </span>
              </li>
            );
          })}
        </ol>
        <p className="rounded-2xl bg-amber-50 p-4 text-sm leading-6 text-amber-950 dark:bg-amber-950/40 dark:text-amber-100">
          Trong lúc chờ, nếu triệu chứng nặng lên, hãy đến cơ sở y tế hoặc gọi 115.
        </p>
      </section>
      {!urgent && <BreathingCard />}
    </div>
  );
}

function StepDot({ state }: { state: StepState }) {
  if (state === "done") {
    return (
      <span className="flex size-7 items-center justify-center rounded-full border-2 border-brand bg-brand text-brand-foreground">
        <Check className="wf-tick size-3.5" strokeWidth={3} aria-hidden="true" style={{ animationDelay: "0.1s" }} />
      </span>
    );
  }
  if (state === "current") {
    return (
      <span className="relative flex size-7 items-center justify-center rounded-full border-2 border-amber-500 bg-card">
        <span aria-hidden="true" className="wf-mo wf-ring absolute -inset-0.5 rounded-full bg-amber-500" />
        <span className="relative size-2.5 rounded-full bg-amber-500" />
      </span>
    );
  }
  return <span className="size-7 rounded-full border-2 border-slate-300 bg-card dark:border-slate-600" />;
}
