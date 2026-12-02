import { Check } from "lucide-react";

import { formatClock, parseDate } from "@/components/patient/history-model";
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
      title: "Bạn đã gửi bản tóm tắt",
      detail: "Những gì bạn kể và hồ sơ sức khỏe đã tới trạm điều dưỡng.",
      time: sentAt ? formatClock(sentAt) : null,
      state: "done",
    },
    {
      key: "claimed",
      title: "Điều dưỡng nhận ca",
      detail: claimed ? "Đã có điều dưỡng phụ trách ca của bạn." : "Ca của bạn đang trong hàng chờ, xếp theo mức độ khẩn.",
      time: null,
      state: claimed ? "done" : "current",
    },
    {
      key: "reviewing",
      title: "Điều dưỡng xem hồ sơ và căn cứ",
      detail: "Đối chiếu những gì bạn kể với tiêu chí phân loại.",
      time: null,
      state: claimed ? "current" : "todo",
    },
    {
      key: "result",
      title: "Kết quả và lời dặn",
      detail: "Mức ưu tiên do điều dưỡng chốt sẽ hiện ở đây.",
      time: null,
      state: "todo",
    },
  ];
}

/**
 * Ca đã gửi nhưng chưa có quyết định: người bệnh thấy hồ sơ của mình đang ở
 * bước nào thay vì một lời "đang chờ" chung chung. Bước hiện tại có vòng sáng
 * chậm; trang tự cập nhật khi điều dưỡng nhận ca hoặc chốt mức (kênh realtime).
 */
export function ReviewTimeline({
  session,
}: {
  session: Pick<SimpleTriageSessionSummaryDTO, "review_status" | "completed_at">;
}) {
  const steps = stepsOf(session);
  return (
    <section
      aria-labelledby="review-timeline-title"
      className="flex flex-col gap-4 rounded-2xl border border-border bg-card p-4 sm:p-6"
    >
      <h3 id="review-timeline-title" className="text-base font-bold leading-7 text-foreground">
        Đang chờ điều dưỡng xác nhận
      </h3>
      <ol className="flex flex-col">
        {steps.map((step, index) => (
          <li key={step.key} aria-current={step.state === "current" ? "step" : undefined} className="flex gap-4">
            <span className="flex w-6 shrink-0 flex-col items-center">
              <StepDot state={step.state} />
              {index < steps.length - 1 && (
                <span
                  aria-hidden="true"
                  className={cn("my-1 min-h-6 w-0.5 flex-1 rounded-full", step.state === "done" ? "bg-brand" : "bg-border")}
                />
              )}
            </span>
            <span className="flex flex-1 flex-col gap-1 pb-4">
              <span className="flex items-baseline justify-between gap-2">
                <span
                  className={cn(
                    "text-base font-semibold leading-6",
                    step.state === "todo" ? "text-muted-foreground" : "text-foreground",
                  )}
                >
                  {step.title}
                </span>
                {step.time && <span className="text-sm text-muted-foreground">{step.time}</span>}
              </span>
              <span className="text-sm leading-6 text-muted-foreground">{step.detail}</span>
            </span>
          </li>
        ))}
      </ol>
      <p className="rounded-2xl bg-amber-50 p-4 text-sm leading-6 text-amber-950 dark:bg-amber-950/40 dark:text-amber-100">
        Trong lúc chờ, nếu triệu chứng nặng lên, hãy đến cơ sở y tế hoặc gọi 115.
      </p>
    </section>
  );
}

function StepDot({ state }: { state: StepState }) {
  if (state === "done") {
    return (
      <span className="flex size-6 items-center justify-center rounded-full bg-brand text-brand-foreground">
        <Check className="size-4" strokeWidth={3} aria-hidden="true" />
      </span>
    );
  }
  if (state === "current") {
    return (
      <span className="relative size-6">
        <span aria-hidden="true" className="journey-halo absolute inset-0 rounded-full bg-brand-edge" />
        <span className="absolute inset-0 flex items-center justify-center rounded-full border-2 border-brand bg-card">
          <span className="size-2 rounded-full bg-brand" />
        </span>
      </span>
    );
  }
  return <span className="size-6 rounded-full border-2 border-dashed border-border bg-card" />;
}
