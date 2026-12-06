import Link from "next/link";
import { ArrowRight } from "lucide-react";

import type { HeroCopy } from "@/components/patient/home/home-copy";
import { cn } from "@/lib/utils";

/**
 * "Việc tiếp theo" trên màn Hôm nay: đúng một việc nên làm ở trạm đang đứng,
 * kèm một lối phụ. Chấm xanh nhịp chậm cạnh nhãn cho biết thẻ này đang chờ
 * người bệnh. Trên máy tính rộng, chữ bên trái và nút bên phải.
 */
export function NextStepCard({ copy, className }: { copy: HeroCopy; className?: string }) {
  return (
    <section
      aria-labelledby="next-step-title"
      className={cn(
        "wf-rise flex flex-col gap-4 rounded-3xl border border-border bg-card p-4 shadow-[0_24px_48px_-40px_rgba(15,23,42,0.6)] sm:p-6 xl:flex-row xl:items-center xl:gap-8",
        className,
      )}
      style={{ animationDelay: "0.6s" }}
    >
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <p className="flex items-center gap-2 text-sm font-bold leading-5 text-brand">
          <span aria-hidden="true" className="relative size-2">
            <span className="wf-mo wf-ring absolute inset-0 rounded-full bg-[var(--wf-light)]" />
            <span className="absolute inset-0 rounded-full bg-brand" />
          </span>
          Việc tiếp theo
        </p>
        <h2 id="next-step-title" className="text-xl font-extrabold leading-7 tracking-tight text-foreground">
          {copy.title}
        </h2>
        <p className="text-base leading-6 text-muted-foreground">{copy.body}</p>
      </div>
      <div className="flex flex-col gap-2 xl:w-72 xl:shrink-0">
        <Link
          href={copy.primary.href}
          className="flex min-h-14 items-center justify-center gap-2 rounded-2xl bg-brand px-6 text-base font-bold text-brand-foreground shadow-[0_10px_20px_-12px_rgba(15,118,110,0.9)] transition-colors duration-[180ms] hover:bg-brand-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-2 focus-visible:ring-offset-card"
        >
          {copy.primary.label}
          <ArrowRight className="size-5" aria-hidden="true" />
        </Link>
        <Link
          href={copy.secondary.href}
          className="flex min-h-11 items-center justify-center rounded-xl px-4 text-base font-bold text-brand transition-colors duration-[180ms] hover:bg-brand-soft hover:text-brand-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
        >
          {copy.secondary.label}
        </Link>
      </div>
    </section>
  );
}
