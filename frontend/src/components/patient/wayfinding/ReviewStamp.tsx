import { cn } from "@/lib/utils";

/**
 * Con dấu "Đã thẩm định" đóng lên kết quả khi điều dưỡng đã chốt: đáp xuống
 * từ to tới đúng cỡ rồi đứng yên, không bật lại. Màu theo kết quả: xanh khi
 * điều dưỡng xác nhận mức của trợ lý, hổ phách khi điều dưỡng điều chỉnh.
 * Chỉ để nhìn: tiêu đề của thẻ kết quả đã nói điều này bằng chữ.
 */
export function ReviewStamp({ adjusted = false, className }: { adjusted?: boolean; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "wf-stamp inline-flex shrink-0 flex-col items-center rounded-xl border-[3px] px-4 py-2 text-sm font-extrabold uppercase leading-5 tracking-[0.06em]",
        adjusted
          ? "border-amber-700 text-amber-800 dark:border-amber-400 dark:text-amber-300"
          : "border-emerald-700 text-emerald-700 dark:border-emerald-400 dark:text-emerald-300",
        className,
      )}
    >
      Đã thẩm định
      <span className="font-bold normal-case tracking-normal">Điều dưỡng</span>
    </span>
  );
}
