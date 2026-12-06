import { Bot, ClipboardList, Stethoscope } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * Hồ sơ đi từ trợ lý sang điều dưỡng: tấm phiếu trượt dọc một vạch xanh mọc
 * dần từ trái sang phải, rồi nằm lại cạnh điều dưỡng. Vòng loang màu hổ phách
 * quanh điều dưỡng nghĩa là ca đang chờ hoặc đang được xem. Chỉ để nhìn; tiến
 * trình đọc được nằm ở dòng thời gian bên dưới.
 */
export function HandOffStrip({ className }: { className?: string }) {
  return (
    <div aria-hidden="true" className={cn("flex items-start gap-4", className)}>
      <span className="flex w-20 shrink-0 flex-col items-center gap-2">
        <span className="flex size-12 items-center justify-center rounded-full bg-sky-600 text-white">
          <Bot className="size-[22px]" />
        </span>
        <span className="whitespace-nowrap text-sm leading-5 text-muted-foreground">Trợ lý</span>
      </span>

      <span className="relative h-12 min-w-0 flex-1">
        <span className="wf-track absolute inset-x-0 top-[23px] h-0.5" />
        <span className="wf-grow-x absolute inset-x-0 top-[23px] h-0.5 bg-brand" style={{ animationDelay: "0.5s" }} />
        <span className="wf-hand-off absolute left-[calc(100%-36px)] top-1.5 flex size-9 items-center justify-center rounded-[10px] border border-border bg-card text-brand shadow-[0_6px_14px_-8px_rgba(15,23,42,0.55)]">
          <ClipboardList className="size-5" />
        </span>
      </span>

      <span className="flex w-20 shrink-0 flex-col items-center gap-2">
        <span className="relative size-12">
          <span className="wf-mo wf-ring absolute inset-0 rounded-full bg-amber-400" style={{ animationDelay: "1.6s" }} />
          <span className="relative flex size-12 items-center justify-center rounded-full bg-amber-100 text-amber-900 dark:bg-amber-900/50 dark:text-amber-100">
            <Stethoscope className="size-[22px]" />
          </span>
        </span>
        <span className="whitespace-nowrap text-sm leading-5 text-muted-foreground">Điều dưỡng</span>
      </span>
    </div>
  );
}
