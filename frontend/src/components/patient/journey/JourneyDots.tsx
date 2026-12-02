import { Fragment } from "react";

import { JOURNEY_STAGES, JOURNEY_TITLES, type JourneyStage } from "@/lib/care-journey";
import { cn } from "@/lib/utils";

interface JourneyDotsProps {
  /** Trạm phiên đang đứng. */
  stage: JourneyStage;
  /** Trạm cuối đã xong (điều dưỡng đã chốt). */
  complete?: boolean;
  /** Phiên đã dừng giữa chừng: trạm hiện tại vẽ nhạt, không như đang chạy. */
  stopped?: boolean;
  className?: string;
}

/** Bốn chấm nhỏ trên thẻ lịch sử: phiên này đã đi tới đâu trong hành trình. */
export function JourneyDots({ stage, complete = false, stopped = false, className }: JourneyDotsProps) {
  const reached = complete ? 4 : stage;
  const label = complete
    ? "Đã đi hết bốn bước của hành trình"
    : `Đang ở bước ${stage} trên 4: ${JOURNEY_TITLES[stage].title.toLowerCase()}${stopped ? ", đã dừng" : ""}`;
  return (
    <span role="img" aria-label={label} className={cn("flex w-full max-w-48 items-center gap-1", className)}>
      {JOURNEY_STAGES.map((s) => {
        const filled = s < reached || (s === reached && (complete || !stopped));
        return (
          <Fragment key={s}>
            <span
              className={cn(
                "size-2 shrink-0 rounded-full",
                filled ? "bg-brand" : s === reached ? "border-2 border-brand" : "bg-border",
              )}
            />
            {s < 4 && <span className={cn("h-0.5 flex-1 rounded-full", s < reached ? "bg-brand" : "bg-border")} />}
          </Fragment>
        );
      })}
    </span>
  );
}
