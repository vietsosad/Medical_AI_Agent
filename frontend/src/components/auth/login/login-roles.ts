import type { UserRole } from "@/store/useAuthStore";

/**
 * Hai phía của màn đăng nhập. Đây CHỈ là lựa chọn trình bày: máy chủ dùng một
 * cổng đăng nhập chung và vai trò thật nằm trong tài khoản, nên một điều dưỡng
 * bấm nhầm tab "Bệnh nhân" vẫn được đưa tới đúng hàng đợi của mình
 * (`getHomeRouteForRole`). Tab chỉ đổi lời lẽ, màu và cảnh minh hoạ.
 */
export type LoginSide = "patient" | "staff";

/** Đường dẫn mở thẳng phía nhân viên, ví dụ từ màn chặn quyền của khu lâm sàng. */
export const STAFF_LOGIN_HREF = "/auth/login?role=staff";

/** Thời gian camera lia + tin nhắn bay sang; trùng với lớp CSS của sân khấu. */
export const SIDE_SWITCH_MS = 1250;

/**
 * Sau khi máy chủ nhận mật khẩu: giữ khoảnh khắc "Đăng nhập thành công" chừng
 * này rồi mới lưu phiên và chuyển trang (trang đích được tải trước trong lúc
 * chờ). Bật "giảm chuyển động" thì chuyển ngay.
 */
export const WELCOME_HOLD_MS = 1000;

export function sideFromSearch(search: string | null): LoginSide {
  if (!search) return "patient";
  return new URLSearchParams(search).get("role") === "staff" ? "staff" : "patient";
}

interface SideCopy {
  title: string;
  description: string;
  emailLabel: string;
  emailPlaceholder: string;
  submit: string;
  pending: string;
}

export const SIDE_COPY: Record<LoginSide, SideCopy> = {
  patient: {
    title: "Chào mừng bạn trở lại",
    description: "Đăng nhập để sàng lọc, xem lại kết quả và nhắn với nhân viên y tế.",
    emailLabel: "Email",
    emailPlaceholder: "vidu@email.com",
    submit: "Đăng nhập",
    pending: "Đang đăng nhập…",
  },
  staff: {
    title: "Vào ca trực",
    description: "Đăng nhập bằng tài khoản nhân viên do cơ sở cấp để mở hàng đợi điều phối.",
    emailLabel: "Email công việc",
    emailPlaceholder: "ten@coso.vn",
    submit: "Vào ca trực",
    pending: "Đang mở ca trực…",
  },
};

/** Lời chào sau khi đăng nhập: theo vai trò THẬT máy chủ trả về, không theo tab. */
export type WelcomeKind = "patient" | "staff" | "admin";

export function welcomeKindForRole(role: UserRole): WelcomeKind {
  if (role === "CLINICAL_NURSE") return "staff";
  if (role === "SYSTEM_ADMIN" || role === "AI_OPS") return "admin";
  return "patient";
}

interface WelcomeCopy {
  /** Câu dưới "Đăng nhập thành công" trong thẻ biểu mẫu. */
  line: string;
  /** Thẻ chào trên sân khấu. */
  eyebrow: string;
  title: string;
  items: readonly { id: string; label: string }[];
}

export const WELCOME_COPY: Record<WelcomeKind, WelcomeCopy> = {
  patient: {
    line: "Đang mở hành trình chăm sóc của bạn…",
    eyebrow: "Hôm nay",
    title: "Hành trình chăm sóc của bạn đang mở",
    items: [
      { id: "profiles", label: "Hồ sơ của bạn và người nhà" },
      { id: "last-session", label: "Lần trò chuyện gần nhất" },
      { id: "messages", label: "Tin nhắn từ nhân viên y tế" },
    ],
  },
  staff: {
    line: "Đang mở hàng đợi điều phối…",
    eyebrow: "Ca trực bắt đầu",
    title: "Hàng đợi của bạn đã sẵn sàng",
    items: [
      { id: "queue", label: "Hàng đợi điều phối" },
      { id: "alerts", label: "Cảnh báo cần xem ngay" },
      { id: "messages", label: "Tin nhắn của người bệnh" },
    ],
  },
  admin: {
    line: "Đang mở trang quản trị…",
    eyebrow: "Quản trị",
    title: "Trang quản trị đã sẵn sàng",
    items: [
      { id: "audit", label: "Nhật ký kiểm toán" },
      { id: "knowledge", label: "Cơ sở tri thức" },
      { id: "guardrails", label: "Bộ chặn an toàn" },
    ],
  },
};

/**
 * Màu nhấn của mỗi phía: lục lam "Family Serenity" cho người bệnh, lam trời
 * "Deep Slate Night ER" cho nhân viên. Cả hai đạt AA với chữ trắng (teal-700
 * 5.5:1, sky-700 5.9:1).
 */
interface SideAccent {
  fill: string;
  ink: string;
  ring: string;
}

export const SIDE_ACCENT: Record<LoginSide, SideAccent> = {
  patient: {
    fill: "bg-teal-700",
    ink: "text-teal-700 dark:text-teal-300",
    ring: "border-teal-700 dark:border-teal-400",
  },
  staff: {
    fill: "bg-sky-700",
    ink: "text-sky-700 dark:text-sky-300",
    ring: "border-sky-700 dark:border-sky-400",
  },
};

export function accentSideForWelcome(kind: WelcomeKind): LoginSide {
  return kind === "patient" ? "patient" : "staff";
}
