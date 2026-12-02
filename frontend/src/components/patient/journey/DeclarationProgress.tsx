"use client";

import { Check } from "lucide-react";

import { avatarInitial, avatarToneClass, relationTitle } from "@/components/patient/family-identity";
import { isOwnProfile } from "@/components/patient/history-model";
import { useActiveProfile } from "@/components/patient/shell/use-active-profile";
import { profileCompleteness } from "@/lib/care-journey";
import { cn } from "@/lib/utils";

/** Mỗi mục đã khai là một lớp giấy mỏng đậu phía sau thẻ, xa dần và nhạt dần. */
const LAYER_CLASSES = [
  "inset-x-3 -bottom-2 bg-card",
  "inset-x-6 -bottom-4 bg-muted",
  "inset-x-9 -bottom-6 bg-card",
  "inset-x-12 -bottom-8 bg-muted",
  "inset-x-16 -bottom-10 bg-card",
] as const;

/**
 * "Thẻ sức khỏe" của người đang được khai báo: năm mục điều dưỡng cần khi thẩm
 * định, mục nào xong, mục nào còn thiếu. Lưu một mục xong thì danh sách hồ sơ
 * được tải lại (useUpdateEhrLite), thẻ dày thêm một lớp và chấm của mục đó
 * chuyển sang tô kín.
 */
export function DeclarationProgress({ className }: { className?: string }) {
  const { active } = useActiveProfile();
  if (!active) return null;
  const completeness = profileCompleteness(active);
  const layers = LAYER_CLASSES.slice(0, completeness.done);

  return (
    <section
      aria-labelledby="declaration-progress-title"
      className={cn("relative", className)}
      style={{ marginBottom: `${completeness.done * 8}px` }}
    >
      {layers
        .map((layerClass, index) => (
          <span
            key={layerClass}
            aria-hidden="true"
            className={cn("layer-settle absolute h-10 rounded-3xl border border-border", layerClass)}
            style={{ animationDelay: `${index * 80}ms` }}
          />
        ))
        .reverse()}
      <div className="relative flex flex-col gap-4 rounded-3xl border border-border bg-card p-4 shadow-sm sm:flex-row sm:items-center sm:gap-6 sm:p-6">
        <div className="flex items-center gap-4">
          <span
            className={cn(
              "flex size-12 shrink-0 items-center justify-center rounded-full text-base font-bold",
              avatarToneClass(active.avatar_color),
            )}
            aria-hidden="true"
          >
            {avatarInitial(active.full_name)}
          </span>
          <span className="flex min-w-0 flex-col">
            <span id="declaration-progress-title" className="truncate text-base font-bold text-foreground">
              Thẻ sức khỏe · {active.full_name}
            </span>
            <span className="text-sm text-muted-foreground">
              {isOwnProfile(active) ? "Hồ sơ của bạn" : relationTitle(active)} · đã khai {completeness.done}/
              {completeness.total} mục
            </span>
          </span>
        </div>
        <ol className="flex flex-1 flex-wrap gap-2 sm:justify-end" aria-label="Các mục của thẻ sức khỏe">
          {completeness.items.map((item) => (
            <li
              key={item.key}
              className={cn(
                "inline-flex min-h-8 items-center gap-2 rounded-full border px-4 text-sm font-semibold",
                item.done
                  ? "border-brand-edge bg-brand-soft text-brand-ink"
                  : "border-dashed border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100",
              )}
            >
              {item.done && <Check className="size-4" strokeWidth={3} aria-hidden="true" />}
              {item.label}
              <span className="sr-only">{item.done ? ", đã khai" : ", còn thiếu"}</span>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
