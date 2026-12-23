"use client";

import type { LucideIcon } from "lucide-react";
import { FlaskConical, Stethoscope, UserRound } from "lucide-react";

import { cn } from "@/lib/utils";

import { DEMO_ACCOUNTS, type DemoAccount } from "./demo-accounts";

const ICONS: Record<DemoAccount["id"], LucideIcon> = {
  patient: UserRound,
  nurse: Stethoscope,
};

/** Màu nhấn theo phía, như công tắc vai trò: lục lam cho người bệnh, lam trời cho nhân viên. */
const TONES: Record<DemoAccount["id"], string> = {
  patient:
    "border-teal-200 bg-white text-teal-900 hover:border-teal-700 hover:bg-teal-50 focus-visible:outline-teal-600 dark:border-teal-900/60 dark:bg-slate-900 dark:text-teal-100 dark:hover:bg-teal-950/50",
  nurse:
    "border-sky-200 bg-white text-sky-900 hover:border-sky-700 hover:bg-sky-50 focus-visible:outline-sky-600 dark:border-sky-900/60 dark:bg-slate-900 dark:text-sky-100 dark:hover:bg-sky-950/50",
};

const ICON_TONES: Record<DemoAccount["id"], string> = {
  patient: "bg-teal-700 text-white",
  nurse: "bg-sky-700 text-white",
};

interface DemoAccountPickerProps {
  onPick: (account: DemoAccount) => void;
  disabled?: boolean;
  className?: string;
}

/**
 * Hai nút điền sẵn tài khoản dùng thử. Bấm chỉ điền biểu mẫu: người xem vẫn tự
 * bấm "Đăng nhập", nên lệnh gọi máy chủ và trang đích đi đúng đường như mọi
 * lần đăng nhập khác.
 */
export function DemoAccountPicker({ onPick, disabled = false, className }: DemoAccountPickerProps) {
  return (
    <section
      aria-labelledby="demo-accounts-title"
      className={cn(
        "rounded-2xl border border-dashed border-slate-300 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-800/50",
        className,
      )}
    >
      <h2
        id="demo-accounts-title"
        className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-slate-100"
      >
        <FlaskConical className="size-4 shrink-0 text-slate-600 dark:text-slate-300" aria-hidden="true" />
        Tài khoản dùng thử
      </h2>
      <p className="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
        Bấm để điền sẵn, rồi bấm Đăng nhập. Bản demo, chỉ nhập dữ liệu giả.
      </p>

      <div className="mt-4 grid grid-cols-2 gap-2">
        {DEMO_ACCOUNTS.map((account) => {
          const Icon = ICONS[account.id];
          return (
            <button
              key={account.id}
              type="button"
              disabled={disabled}
              onClick={() => onPick(account)}
              aria-label={`Điền sẵn tài khoản ${account.label.toLowerCase()} dùng thử`}
              className={cn(
                "flex min-h-12 min-w-0 items-center gap-2 rounded-xl border p-2 text-left transition-colors duration-200",
                "focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-not-allowed disabled:opacity-60",
                TONES[account.id],
              )}
            >
              <span
                aria-hidden="true"
                className={cn("grid size-8 shrink-0 place-items-center rounded-lg", ICON_TONES[account.id])}
              >
                <Icon className="size-4" />
              </span>
              <span className="truncate text-sm font-bold">{account.label}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
