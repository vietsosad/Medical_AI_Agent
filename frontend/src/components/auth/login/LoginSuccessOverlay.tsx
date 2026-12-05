import { Check } from "lucide-react";

import { cn } from "@/lib/utils";

import {
  SIDE_ACCENT,
  WELCOME_COPY,
  WELCOME_HOLD_MS,
  accentSideForWelcome,
  type WelcomeKind,
} from "./login-roles";

/**
 * Phủ lên thẻ biểu mẫu ngay khi máy chủ nhận mật khẩu: dấu tích nảy lên và tự
 * vẽ, hai vòng lan ra, thanh tiến trình chạy đúng bằng thời gian giữ trước khi
 * chuyển trang. Câu chữ theo vai trò THẬT của tài khoản, không theo tab đang
 * chọn -- điều dưỡng bấm nhầm tab "Bệnh nhân" vẫn đọc "Đang mở hàng đợi".
 *
 * Nằm ngoài `GuestGuard`: lúc phiên được lưu, GuestGuard đổi biểu mẫu thành
 * dòng "đang chuyển trang", còn lớp phủ này vẫn ở nguyên cho tới khi trang
 * đích hiện ra.
 */
export function LoginSuccessOverlay({ kind }: { kind: WelcomeKind }) {
  const accent = SIDE_ACCENT[accentSideForWelcome(kind)];

  return (
    <div className="absolute inset-0 z-20 flex flex-col items-center justify-center gap-4 bg-card p-8 text-center animate-in fade-in duration-300 motion-reduce:animate-none">
      <div aria-hidden="true" className="relative size-24">
        <span className={cn("login-ping absolute inset-0 rounded-full border-2", accent.ring)} style={{ animationDelay: "300ms" }} />
        <span className={cn("login-ping absolute inset-0 rounded-full border-2", accent.ring)} style={{ animationDelay: "900ms" }} />
        <span className={cn("login-pop absolute inset-0 flex items-center justify-center rounded-full text-white", accent.fill)}>
          <Check className="login-tick size-11" strokeWidth={2.6} />
        </span>
      </div>
      <div role="status" className="mt-2 flex flex-col items-center gap-2">
        <h2 className="text-2xl font-extrabold tracking-tight text-foreground">Đăng nhập thành công</h2>
        <p className="text-base text-muted-foreground">{WELCOME_COPY[kind].line}</p>
      </div>
      <div aria-hidden="true" className="h-2 w-56 overflow-hidden rounded-full bg-muted">
        <span
          className={cn("login-fill block h-full", accent.fill)}
          style={{ animationDuration: `${WELCOME_HOLD_MS}ms`, animationDelay: "0ms" }}
        />
      </div>
    </div>
  );
}
