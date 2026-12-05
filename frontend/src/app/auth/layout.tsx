import type { ReactNode } from "react";

interface AuthLayoutProps {
  children: ReactNode;
}

/**
 * Vỏ chung của mọi màn xác thực. Mỗi nhánh tự dựng bố cục của mình:
 * - `/auth/login` -- sân khấu "Hai phía của một ca" (bệnh nhân / nhân viên y tế);
 * - `(panel)/*` -- đăng ký, mã xác minh, quên mật khẩu, OAuth callback: thẻ
 *   biểu mẫu cạnh bảng thông tin.
 * Cả hai đều tự bọc `GuestGuard` quanh đúng phần biểu mẫu.
 */
export default function AuthLayout({ children }: AuthLayoutProps) {
  return <main className="flex flex-1 flex-col">{children}</main>;
}
