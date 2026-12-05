import type { Metadata } from "next";

import { LoginScreen } from "@/components/auth/login/LoginScreen";

export const metadata: Metadata = {
  title: "Đăng nhập | AI Triage",
  description:
    "Đăng nhập cho người bệnh, người nhà và nhân viên y tế. Đang cấp cứu? Gọi 115, không cần đăng nhập.",
};

/**
 * Đăng nhập: sân khấu "Hai phía của một ca" (bệnh nhân / nhân viên y tế) cạnh
 * thẻ biểu mẫu. Toàn bộ tương tác nằm trong `LoginScreen`; trang này chỉ là
 * vỏ máy chủ để khai báo metadata.
 */
export default function LoginPage() {
  return <LoginScreen />;
}
