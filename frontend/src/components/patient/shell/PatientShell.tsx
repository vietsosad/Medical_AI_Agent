"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, LogOut } from "lucide-react";
import { toast } from "sonner";

import { PatientNotificationBell } from "@/components/shared/PatientNotificationBell";
import { PatientBottomNav, activeBottomNavHref } from "@/components/shared/PatientBottomNav";
import { ThemeToggle } from "@/components/shared/ThemeToggle";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/store/useAuthStore";

import { PATIENT_HOME_HREF, patientNavItems } from "./patient-nav";
import { ProfileQuickSwitch } from "./ProfileQuickSwitch";

/** Chiều cao thanh trên (điện thoại 3.5rem, máy tính 4rem); màn hội thoại trừ đúng khoảng này. */
export const PATIENT_TOPBAR_CLASS = "h-14 lg:h-16";

function BrandLink({ compact = false }: { compact?: boolean }) {
  return (
    <Link
      href={PATIENT_HOME_HREF}
      className="flex items-center gap-4 rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
      aria-label="AI Triage, về trang Hôm nay"
    >
      <span
        className={cn(
          "flex shrink-0 items-center justify-center rounded-xl bg-brand text-brand-foreground",
          compact ? "size-8" : "size-10",
        )}
        aria-hidden="true"
      >
        <Activity className={compact ? "size-4" : "size-5"} strokeWidth={2.5} />
      </span>
      <span className="flex flex-col">
        <span className="text-base font-extrabold leading-5 tracking-tight text-foreground">AI Triage</span>
        {!compact && <span className="text-sm leading-5 text-muted-foreground">Góc sức khỏe của bạn</span>}
      </span>
    </Link>
  );
}

/**
 * Vỏ riêng của người bệnh, thay cho thanh điều hướng chung của trang chủ.
 *
 * - Máy tính: thanh bên cố định (thương hiệu, hồ sơ đang xem, bốn mục theo thứ
 *   tự hành trình, lời nhắc 115 bằng chữ) và một thanh tiện ích mảnh phía trên
 *   nội dung (thông báo, giao diện sáng/tối, đăng xuất).
 * - Điện thoại: thanh trên gọn và thanh điều hướng đáy.
 *
 * Nút gọi 115 không đặt ở đây: theo quy ước của sản phẩm, nút gọi chỉ xuất hiện
 * với phiên đã bị gắn cờ hoặc kết quả ESI 1/2; nơi khác chỉ nhắc bằng chữ.
 */
export function PatientShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() ?? "";
  const items = patientNavItems();
  const activeHref = activeBottomNavHref(pathname, items);
  const user = useAuthStore((state) => state.user);
  const logout = useAuthStore((state) => state.logout);
  const isGuest = user?.role === "GUEST";

  const handleLogout = async () => {
    await logout(true);
    toast.success("Đã đăng xuất.");
  };

  return (
    <div className="flex min-h-dvh w-full">
      <aside
        aria-label="Điều hướng của bạn"
        className="sticky top-0 hidden h-dvh w-72 shrink-0 flex-col gap-6 overflow-y-auto border-r border-border bg-card px-4 py-6 lg:flex print:hidden"
      >
        <div className="px-2">
          <BrandLink />
        </div>
        {!isGuest && <ProfileQuickSwitch />}
        <nav aria-label="Các mục">
          <ul className="flex flex-col gap-1">
            {items.map((item) => {
              const active = item.href === activeHref;
              const Icon = item.icon;
              return (
                <li key={item.key}>
                  <Link
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "flex min-h-12 items-center gap-4 rounded-xl px-4 text-base transition-colors duration-[180ms] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                      active
                        ? "bg-brand-soft font-semibold text-brand-ink"
                        : "font-medium text-muted-foreground hover:bg-muted hover:text-foreground",
                    )}
                  >
                    <Icon className="size-5 shrink-0" aria-hidden="true" />
                    {item.railLabel}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        <p className="mt-auto rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-950 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100">
          <strong className="block font-semibold">Có dấu hiệu nguy kịch?</strong>
          Khó thở nặng, đau ngực dữ dội, ngất hoặc yếu liệt đột ngột: gọi <strong>115</strong> ngay, đừng chờ trò chuyện.
        </p>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header
          className={cn(
            "sticky top-0 z-30 flex shrink-0 items-center gap-2 border-b border-border bg-card/95 px-4 backdrop-blur-sm lg:px-8 print:hidden",
            PATIENT_TOPBAR_CLASS,
          )}
        >
          <div className="lg:hidden">
            <BrandLink compact />
          </div>
          <span className="flex-1" />
          {user && (
            <span className="hidden max-w-64 truncate text-sm font-medium text-muted-foreground lg:inline">
              {user.name || user.email}
            </span>
          )}
          {!isGuest && <PatientNotificationBell />}
          <ThemeToggle />
          <button
            type="button"
            onClick={() => void handleLogout()}
            aria-label="Đăng xuất"
            title="Đăng xuất"
            className="flex size-11 shrink-0 items-center justify-center rounded-xl text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
          >
            <LogOut className="size-5" aria-hidden="true" />
          </button>
        </header>
        <main id="patient-main" className="mx-auto flex w-full max-w-6xl flex-1 flex-col px-4 py-4 sm:px-6 lg:px-8 lg:py-6">
          {children}
        </main>
        <div className="print:hidden">
          <PatientBottomNav />
        </div>
      </div>
    </div>
  );
}
