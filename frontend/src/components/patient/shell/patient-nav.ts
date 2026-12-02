import { ClipboardList, History, Home, MessageSquare, type LucideIcon } from "lucide-react";

import { triageHistoryListHref, triageStartHref } from "@/lib/agent-mode";

/** Màn đầu tiên của người bệnh sau khi đăng nhập. */
export const PATIENT_HOME_HREF = "/home";

/**
 * Mọi tiền tố đường dẫn thuộc không gian riêng của người bệnh. Thanh điều
 * hướng chung của trang chủ ẩn đi trên các tuyến này: vỏ PatientShell lo phần
 * điều hướng.
 */
export const PATIENT_ROUTE_PREFIXES = [PATIENT_HOME_HREF, "/profile", "/triage-pilot", "/triage", "/history"] as const;

export function isPatientRoute(pathname: string): boolean {
  return PATIENT_ROUTE_PREFIXES.some((prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`));
}

export interface PatientNavItem {
  key: "home" | "profile" | "chat" | "history";
  href: string;
  /** Nhãn ngắn trên thanh điều hướng đáy của điện thoại. */
  label: string;
  /** Nhãn đầy đủ trên thanh bên của máy tính. */
  railLabel: string;
  icon: LucideIcon;
  /** Mọi tiền tố đường dẫn thuộc mục này, cả bản pilot lẫn bản DeepAgent. */
  match: readonly string[];
}

/**
 * Bốn mục của người bệnh, theo đúng thứ tự hành trình: hôm nay, hồ sơ, trò
 * chuyện, lịch sử. Đường dẫn "Sàng lọc"/"Lịch sử" theo công tắc của
 * @/lib/agent-mode.
 */
export function patientNavItems(): PatientNavItem[] {
  return [
    { key: "home", href: PATIENT_HOME_HREF, label: "Hôm nay", railLabel: "Hôm nay", icon: Home, match: [PATIENT_HOME_HREF] },
    {
      key: "profile",
      href: "/profile",
      label: "Hồ sơ",
      railLabel: "Hồ sơ sức khỏe",
      icon: ClipboardList,
      match: ["/profile"],
    },
    {
      key: "chat",
      href: triageStartHref(),
      label: "Sàng lọc",
      railLabel: "Trò chuyện sàng lọc",
      icon: MessageSquare,
      match: ["/triage-pilot", "/triage"],
    },
    {
      key: "history",
      href: triageHistoryListHref(),
      label: "Lịch sử",
      railLabel: "Lịch sử",
      icon: History,
      match: ["/triage-pilot/history", "/history"],
    },
  ];
}
