import React from "react";
import { BellRing, CircleCheck, PhoneCall, Siren } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * Cho người bệnh biết cảnh báo nguy kịch của họ đang ở đâu (roadmap Phase 2).
 *
 * Ba trạng thái, đọc thẳng từ máy chủ -- màn này không tự đoán:
 * - `escalationDue`: đã quá thời hạn mà chưa ai nhận. Đây là nhánh "không có ai
 *   trực": không bảo người bệnh chờ hàng đợi nữa, mà chỉ thẳng tới 115 / cơ sở
 *   y tế gần nhất. Dùng `role="alert"` + `aria-live="assertive"`.
 * - đã có người nhận (`acknowledgedAt`): báo yên tâm, kèm giờ nhận.
 * - còn lại: đã báo điều dưỡng trực và đang chờ nhận -- vẫn kèm nút 115, vì
 *   chờ người xem không bao giờ là lý do để người bệnh chần chừ.
 *
 * Hệ thống không tự gọi 115 thay ai; nút gọi là hành động của người bệnh.
 */
export interface SimpleAttentionStatusProps {
  acknowledgedAt: string | null | undefined;
  escalationDue: boolean | undefined;
  /** Ẩn nút 115 riêng khi màn đã có sẵn một nút 115 ngay bên cạnh. */
  hideCallLink?: boolean;
  className?: string;
}

function formatTime(iso: string): string | null {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
}

const CALL_LINK_CLASS =
  "flex min-h-11 shrink-0 items-center gap-2 rounded-xl bg-rose-700 px-4 text-base font-extrabold text-white transition-colors hover:bg-rose-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 focus-visible:ring-offset-2";

function CallLink({ pulse = false }: { pulse?: boolean }) {
  return (
    <a href="tel:115" aria-label="Gọi Tổng đài Cấp cứu Quốc gia 115" className={cn(CALL_LINK_CLASS, pulse && "ring-pulse")}>
      <PhoneCall className="size-4 shrink-0" aria-hidden="true" />
      Gọi 115
    </a>
  );
}

export function SimpleAttentionStatus({
  acknowledgedAt,
  escalationDue,
  hideCallLink = false,
  className,
}: SimpleAttentionStatusProps) {
  if (escalationDue && !acknowledgedAt) {
    return (
      <div
        role="alert"
        aria-live="assertive"
        data-attention-state="escalation"
        className={cn(
          "flex flex-wrap items-center justify-between gap-4 border-b border-rose-300 bg-rose-100 px-4 py-2 dark:border-rose-800 dark:bg-rose-950/60 sm:px-6",
          className,
        )}
      >
        <div className="flex min-w-0 items-start gap-2">
          <Siren className="mt-0.5 size-5 shrink-0 text-rose-700 dark:text-rose-300" aria-hidden="true" />
          <div className="min-w-0">
            <p className="text-sm font-bold text-rose-900 dark:text-rose-100">
              Chưa có điều dưỡng nhận cảnh báo của bạn.
            </p>
            <p className="text-sm text-rose-900 dark:text-rose-100">
              Đừng chờ thêm: gọi 115 hoặc đến cơ sở y tế gần nhất ngay.
            </p>
          </div>
        </div>
        {!hideCallLink && <CallLink pulse />}
      </div>
    );
  }

  if (acknowledgedAt) {
    const time = formatTime(acknowledgedAt);
    return (
      <div
        role="status"
        aria-live="polite"
        data-attention-state="acknowledged"
        className={cn(
          "flex items-center gap-2 border-b border-emerald-200 bg-emerald-50 px-4 py-2 dark:border-emerald-900 dark:bg-emerald-950/40 sm:px-6",
          className,
        )}
      >
        <CircleCheck className="size-4 shrink-0 text-emerald-700 dark:text-emerald-300" aria-hidden="true" />
        <p className="text-sm font-semibold text-emerald-900 dark:text-emerald-100">
          Điều dưỡng đã nhận cảnh báo{time ? ` lúc ${time}` : ""}. Nếu thấy tệ hơn, vẫn gọi 115 ngay.
        </p>
      </div>
    );
  }

  return (
    <div
      role="status"
      aria-live="polite"
      data-attention-state="pending"
      className={cn(
        "flex flex-wrap items-center justify-between gap-4 border-b border-amber-200 bg-amber-50 px-4 py-2 dark:border-amber-900 dark:bg-amber-950/40 sm:px-6",
        className,
      )}
    >
      <div className="flex min-w-0 items-center gap-2">
        <BellRing className="size-4 shrink-0 text-amber-700 dark:text-amber-300" aria-hidden="true" />
        <p className="text-sm font-semibold text-amber-900 dark:text-amber-100">
          Đã báo điều dưỡng trực, đang chờ nhận. Có dấu hiệu nguy kịch? Đừng chờ.
        </p>
      </div>
      {!hideCallLink && <CallLink />}
    </div>
  );
}
