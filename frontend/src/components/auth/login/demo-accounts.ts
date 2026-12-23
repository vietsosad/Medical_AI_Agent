import type { LoginSide } from "./login-roles";

/**
 * Tài khoản dùng thử cho bản demo công khai. Đăng ký thật cần OTP qua email,
 * mà bản demo không gửi email, nên trang đăng nhập cho người xem điền sẵn một
 * trong hai tài khoản này.
 *
 * Phải trùng với `scripts/seed_demo_accounts.py`, nơi tạo ra chúng trong cơ sở
 * dữ liệu (tests/test_demo_login_accounts.py giữ hai bên khớp nhau).
 */
export interface DemoAccount {
  id: "patient" | "nurse";
  /** Phía của màn đăng nhập ứng với vai trò của tài khoản. */
  side: LoginSide;
  label: string;
  email: string;
  password: string;
}

export const DEMO_ACCOUNTS: readonly DemoAccount[] = [
  {
    id: "patient",
    side: "patient",
    label: "Bệnh nhân",
    email: "demo.patient@ai20k.local",
    password: "DemoPatient123!",
  },
  {
    id: "nurse",
    side: "staff",
    label: "Điều dưỡng",
    email: "demo.nurse@ai20k.local",
    password: "DemoNurse123!",
  },
];

/**
 * Chỉ bản demo bật `NEXT_PUBLIC_DEMO_LOGIN="YES"`. Mặc định tắt, nên một bản
 * triển khai thật không bao giờ hiện mật khẩu nào trên trang đăng nhập.
 */
export function isDemoLoginEnabled(): boolean {
  return process.env.NEXT_PUBLIC_DEMO_LOGIN === "YES";
}
