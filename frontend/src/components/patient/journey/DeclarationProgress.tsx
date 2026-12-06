"use client";

import Link from "next/link";
import { ArrowRight, Check, Droplet, IdCard, Pill, ShieldAlert, Users, type LucideIcon } from "lucide-react";

import { relationTitle } from "@/components/patient/family-identity";
import { isOwnProfile } from "@/components/patient/history-model";
import { startChatHref } from "@/components/patient/home/home-copy";
import { useActiveProfile } from "@/components/patient/shell/use-active-profile";
import { PROFILE_READY_MIN_ITEMS, profileCompleteness, type CompletenessKey } from "@/lib/care-journey";
import { cn } from "@/lib/utils";

const ITEM_ICONS: Record<CompletenessKey, LucideIcon> = {
  basic: IdCard,
  blood: Droplet,
  history: Pill,
  allergy: ShieldAlert,
  contact: Users,
};

/** Vòng tiến độ của phiếu: mỗi mục đã khai tô thêm một phần năm. */
function ProgressRing({ done, total }: { done: number; total: number }) {
  return (
    <span className="relative size-16 shrink-0">
      <svg aria-hidden="true" viewBox="0 0 64 64" className="size-16 -rotate-90">
        <circle cx="32" cy="32" r="26" fill="none" strokeWidth="6" className="stroke-muted" />
        <circle
          cx="32"
          cy="32"
          r="26"
          fill="none"
          strokeWidth="6"
          strokeLinecap="round"
          pathLength={100}
          className="stroke-brand transition-[stroke-dasharray] duration-[600ms] ease-out motion-reduce:transition-none"
          style={{ strokeDasharray: `${(done / total) * 100} 100` }}
        />
      </svg>
      <span className="absolute inset-0 flex items-center justify-center text-base font-extrabold text-foreground">
        {done}/{total}
      </span>
    </span>
  );
}

/**
 * "Phiếu khám" ở quầy tiếp đón: năm mục điều dưỡng dựa vào khi thẩm định, của
 * đúng người đang được khai. Kẹp giấy trên đầu thẻ, vòng tiến độ đầy dần theo
 * từng mục; lưu một mục xong thì danh sách hồ sơ được tải lại
 * (useUpdateEhrLite), vòng tô thêm và dấu tích của mục đó vẽ ra. Đủ ba mục
 * thì mở lối sang phòng sàng lọc.
 */
export function DeclarationProgress({ className }: { className?: string }) {
  const { active } = useActiveProfile();
  if (!active) return null;
  const completeness = profileCompleteness(active);
  const ready = completeness.done >= PROFILE_READY_MIN_ITEMS;
  const needed = PROFILE_READY_MIN_ITEMS - completeness.done;
  const owner = isOwnProfile(active) ? "Hồ sơ của bạn" : relationTitle(active);

  return (
    <section
      aria-labelledby="declaration-progress-title"
      className={cn("relative rounded-3xl border border-border bg-card px-4 pb-4 pt-6 shadow-sm sm:px-6 sm:pb-6", className)}
    >
      <span
        aria-hidden="true"
        className="absolute -top-2 left-1/2 h-4 w-[88px] -translate-x-1/2 rounded-lg bg-slate-300 shadow-[inset_0_-3px_0_rgb(148_163_184)] dark:bg-slate-600 dark:shadow-[inset_0_-3px_0_rgb(71_85_105)]"
      />
      <div className="flex flex-wrap items-center gap-4">
        <ProgressRing done={completeness.done} total={completeness.total} />
        <div className="min-w-0 flex-1">
          <h2 id="declaration-progress-title" className="truncate text-lg font-extrabold leading-7 text-foreground">
            Phiếu khám · {active.full_name}
          </h2>
          <p className="text-sm leading-5 text-muted-foreground">
            {owner} ·{" "}
            {ready
              ? "Đủ để điều dưỡng đánh giá. Thêm mục còn lại giúp kết quả sát hơn."
              : `Cần ít nhất ${PROFILE_READY_MIN_ITEMS} mục để điều dưỡng đánh giá đúng.`}
          </p>
        </div>
        {ready ? (
          <Link
            href={startChatHref(active.id)}
            className="inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-2xl bg-brand px-6 text-base font-bold text-brand-foreground transition-colors duration-[180ms] hover:bg-brand-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-2 focus-visible:ring-offset-card sm:w-auto"
          >
            Sang phòng sàng lọc
            <ArrowRight className="size-5" aria-hidden="true" />
          </Link>
        ) : (
          <p className="w-full rounded-2xl bg-muted px-4 py-2 text-sm font-semibold leading-6 text-foreground sm:w-auto">
            Cần thêm {needed} mục để sang phòng sàng lọc
          </p>
        )}
      </div>
      <ol className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-3" aria-label="Các mục của phiếu khám">
        {completeness.items.map((item) => {
          const Icon = ITEM_ICONS[item.key];
          return (
            <li
              key={item.key}
              className={cn(
                "flex min-h-14 items-center gap-4 rounded-2xl border p-2 transition-colors duration-300",
                item.done ? "border-brand-edge bg-brand-soft" : "border-border bg-card",
              )}
            >
              <span
                aria-hidden="true"
                className={cn(
                  "flex size-10 shrink-0 items-center justify-center rounded-xl transition-colors duration-300",
                  item.done ? "bg-card text-brand" : "bg-muted text-muted-foreground",
                )}
              >
                <Icon className="size-5" />
              </span>
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="text-base font-semibold leading-6 text-foreground">{item.label}</span>
                <span
                  className={cn(
                    "text-sm leading-5",
                    item.done ? "font-semibold text-brand-ink" : "text-muted-foreground",
                  )}
                >
                  {item.done ? "Đã khai" : "Chưa khai"}
                </span>
              </span>
              <span
                aria-hidden="true"
                className={cn(
                  "flex size-7 shrink-0 items-center justify-center rounded-full border-2 transition-colors duration-300",
                  item.done ? "border-brand bg-brand text-brand-foreground" : "border-slate-300 bg-card dark:border-slate-600",
                )}
              >
                {item.done && (
                  <Check className="wf-tick size-4" strokeWidth={3} style={{ animationDelay: "0.2s" }} />
                )}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
