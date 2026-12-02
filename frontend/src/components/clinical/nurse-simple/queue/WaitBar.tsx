import { WAIT_CRITICAL_MINUTES, WAIT_WARNING_MINUTES } from "@/components/clinical/nurse-simple/wait-time";
import { cn } from "@/lib/utils";

/** Thanh đo hết cỡ ở mốc này; chờ lâu hơn thì thanh đầy, con số bên trên vẫn nói đúng bao lâu. */
export const WAIT_BAR_SPAN_MINUTES = 90;

/** Phần của thanh, 0..1. */
export function waitBarShare(minutes: number): number {
  return Math.min(1, Math.max(0, minutes) / WAIT_BAR_SPAN_MINUTES);
}

const MARKS = [WAIT_WARNING_MINUTES, WAIT_CRITICAL_MINUTES] as const;

/**
 * Thời gian chờ thành một vạch đo ngắn dưới con số, có hai khấc ở đúng hai mốc
 * tô màu của bảng ca (30 và 60 phút). Nhìn lướt cả hàng chờ là thấy ca nào sắp
 * chạm khấc. Chỉ để nhìn: con số và nhãn chữ bên trên đã nói đủ, nên ẩn khỏi
 * trình đọc màn hình. Màu đi cùng nhãn chữ, không bao giờ đứng một mình.
 */
export function WaitBar({ minutes, className }: { minutes: number; className?: string }) {
  const fill =
    minutes >= WAIT_CRITICAL_MINUTES ? "bg-rose-500" : minutes >= WAIT_WARNING_MINUTES ? "bg-amber-400" : "bg-emerald-500";
  return (
    <span aria-hidden="true" className={cn("relative mt-2 block h-1.5 w-full max-w-40 rounded-full bg-muted", className)}>
      <span
        style={{ width: `${waitBarShare(minutes) * 100}%` }}
        className={cn("absolute inset-y-0 left-0 rounded-full transition-[width] duration-500 ease-out motion-reduce:transition-none", fill)}
      />
      {MARKS.map((mark) => (
        <span
          key={mark}
          style={{ left: `${(mark / WAIT_BAR_SPAN_MINUTES) * 100}%` }}
          className="absolute -inset-y-0.5 w-0.5 -translate-x-1/2 rounded-full bg-card ring-1 ring-border"
        />
      ))}
    </span>
  );
}
