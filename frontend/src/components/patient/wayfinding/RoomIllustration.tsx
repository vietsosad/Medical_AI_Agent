import { Check, ClipboardList, FileCheck, Stethoscope } from "lucide-react";

import type { JourneyStage } from "@/lib/care-journey";
import { cn } from "@/lib/utils";

export type RoomLook = "done" | "current" | "upcoming";

/**
 * Hình minh hoạ trong ô phòng của sơ đồ trên máy tính: mỗi phòng một việc
 * đang diễn ra. Quầy tiếp đón là tấm phiếu đang được điền, phòng sàng lọc là
 * hai bong bóng trò chuyện thay nhau hiện, phòng điều dưỡng là ống nghe với
 * nét điện tim chạy, quầy kết quả là tờ kết quả đang chờ. Phòng đã xong đứng
 * yên với dấu tích; phòng chưa tới chạy nhạt màu. Chỉ để nhìn.
 */
export function RoomIllustration({ stage, look }: { stage: JourneyStage; look: RoomLook }) {
  const active = look !== "done";
  return (
    <div
      aria-hidden="true"
      className={cn(
        "relative flex h-24 items-center justify-center overflow-hidden rounded-2xl",
        look === "done" && "bg-brand-soft text-brand",
        look === "current" &&
          (stage === 2
            ? "bg-sky-50 text-sky-700 dark:bg-sky-950/40 dark:text-sky-300"
            : "bg-brand-soft text-brand"),
        look === "upcoming" && "bg-muted text-muted-foreground",
      )}
    >
      {stage === 1 && <Intake active={active} look={look} />}
      {stage === 2 && <Conversation look={look} />}
      {stage === 3 && <Review active={active} look={look} />}
      {stage === 4 && <FileCheck className={cn("size-10", active && "wf-float")} strokeWidth={1.6} />}
      {look === "done" && (
        <span className="wf-pop absolute left-1/2 top-1/2 ml-2 mt-2 flex size-6 items-center justify-center rounded-full border-2 border-card bg-emerald-600 text-white">
          <Check className="size-3.5" strokeWidth={3} />
        </span>
      )}
    </div>
  );
}

/** Tấm phiếu: ba dòng kẻ lần lượt được điền khi đang ở quầy. */
function Intake({ active, look }: { active: boolean; look: RoomLook }) {
  return (
    <span className="relative">
      <ClipboardList className="size-11" strokeWidth={1.6} />
      {active && look === "current" && (
        <span className="absolute -right-8 top-2 flex w-6 flex-col gap-2">
          {[0, 1, 2].map((row) => (
            <span
              key={row}
              className="wf-write h-1 origin-left rounded-full bg-current"
              style={{ animationDelay: `${row * 0.6}s` }}
            />
          ))}
        </span>
      )}
    </span>
  );
}

/** Hai bong bóng: trợ lý đang gõ, rồi người bệnh trả lời. */
function Conversation({ look }: { look: RoomLook }) {
  const moving = look === "current";
  return (
    <>
      <span
        className={cn(
          "absolute left-3 top-4 flex h-8 items-center gap-1 rounded-[12px_12px_12px_4px] px-3",
          look === "current" ? "bg-sky-600" : look === "done" ? "bg-brand/70" : "bg-slate-300 dark:bg-slate-600",
          moving && "wf-chat",
        )}
      >
        {[0, 1, 2].map((dot) => (
          <span
            key={dot}
            className={cn("size-1.5 rounded-full bg-white", moving && "wf-dot")}
            style={{ animationDelay: `${dot * 0.15}s` }}
          />
        ))}
      </span>
      <span
        className={cn(
          "absolute bottom-4 right-3 flex h-7 w-16 items-center justify-center rounded-[12px_12px_4px_12px]",
          look === "upcoming" ? "bg-slate-300 dark:bg-slate-600" : "bg-brand",
          moving && "wf-chat",
        )}
        style={moving ? { animationDelay: "1.6s" } : undefined}
      >
        <span className="h-1.5 w-10 rounded-full bg-white/70" />
      </span>
    </>
  );
}

/** Ống nghe và nét điện tim: điều dưỡng đang xem hồ sơ. */
function Review({ active, look }: { active: boolean; look: RoomLook }) {
  return (
    <span className="flex flex-col items-center gap-2">
      <Stethoscope className="size-9" strokeWidth={1.6} />
      <svg viewBox="0 0 72 16" fill="none" className="h-4 w-[72px]">
        <path
          d="M0 8H24L28 2L33 14L37 5L40 8H72"
          strokeWidth={2}
          strokeLinejoin="round"
          className={look === "upcoming" ? "stroke-border" : "stroke-brand-edge"}
        />
        {active && (
          <path
            d="M0 8H24L28 2L33 14L37 5L40 8H72"
            pathLength={100}
            strokeWidth={2}
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeDasharray="30 70"
            className={cn("wf-ecg", look === "upcoming" ? "stroke-slate-400" : "stroke-brand")}
            style={{ animationDuration: "2.4s" }}
          />
        )}
      </svg>
    </span>
  );
}
