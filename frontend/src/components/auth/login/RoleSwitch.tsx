"use client";

import type { LucideIcon } from "lucide-react";
import { Stethoscope, UserRound } from "lucide-react";

import { cn } from "@/lib/utils";

import { SIDE_ACCENT, type LoginSide } from "./login-roles";

interface RoleOption {
  side: LoginSide;
  label: string;
  Icon: LucideIcon;
}

const OPTIONS: readonly RoleOption[] = [
  { side: "patient", label: "Bệnh nhân", Icon: UserRound },
  { side: "staff", label: "Nhân viên y tế", Icon: Stethoscope },
];

interface RoleSwitchProps {
  side: LoginSide;
  onSelect: (side: LoginSide) => void;
  disabled?: boolean;
}

/**
 * Chọn phía để xem lời lẽ và cảnh minh hoạ phù hợp. Hai nút bật/tắt
 * (`aria-pressed`) trong một nhóm có nhãn: lựa chọn không gửi gì lên máy chủ,
 * vai trò thật do tài khoản quyết định.
 *
 * Nút trượt dùng đường cong có nảy nhẹ -- ngoại lệ đã duyệt riêng cho màn
 * này (xem ghi chú trong globals.css); bật "giảm chuyển động" thì đổi tức thì.
 */
export function RoleSwitch({ side, onSelect, disabled = false }: RoleSwitchProps) {
  return (
    <div
      role="group"
      aria-label="Bạn đăng nhập với tư cách"
      className="relative grid grid-cols-2 rounded-2xl bg-slate-100 p-2 dark:bg-slate-800"
    >
      <span
        aria-hidden="true"
        className={cn(
          "absolute inset-y-2 left-2 w-[calc(50%-0.5rem)] rounded-xl shadow-[0_8px_18px_-10px_rgb(15_23_42/0.7)]",
          "transition-[translate,background-color] duration-[550ms] ease-[cubic-bezier(0.34,1.45,0.64,1)] motion-reduce:transition-none",
          SIDE_ACCENT[side].fill,
          side === "staff" ? "translate-x-full" : "translate-x-0",
        )}
      />
      {OPTIONS.map(({ side: option, label, Icon }) => {
        const active = option === side;
        return (
          <button
            key={option}
            type="button"
            aria-pressed={active}
            disabled={disabled}
            onClick={() => onSelect(option)}
            className={cn(
              "relative z-10 inline-flex min-h-12 min-w-0 items-center justify-center gap-2 rounded-xl px-2 text-sm font-bold transition-colors duration-300 disabled:cursor-not-allowed min-[400px]:text-base",
              "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-600",
              active ? "text-white" : "text-slate-700 hover:text-slate-950 dark:text-slate-200 dark:hover:text-white",
            )}
          >
            {/* Biểu tượng chỉ hiện khi đủ chỗ: trên điện thoại hẹp, nhãn đầy đủ quan trọng hơn. */}
            <Icon className="hidden size-5 shrink-0 sm:block" aria-hidden="true" />
            <span className="truncate">{label}</span>
          </button>
        );
      })}
    </div>
  );
}
