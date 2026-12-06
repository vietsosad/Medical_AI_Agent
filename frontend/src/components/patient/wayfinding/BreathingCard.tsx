import { Wind } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * Bài thở ngắn trong lúc chờ điều dưỡng: vòng tròn nở 4 giây, thu 6 giây
 * (chu kỳ 10 giây của `.wf-breathe`). Chỉ hiện cho ca không khẩn: ca ESI 1/2
 * phải gọi 115, không ngồi thở chờ. Bật "giảm chuyển động" thì vòng đứng yên,
 * lời hướng dẫn vẫn đủ để làm theo.
 */
export function BreathingCard({ className }: { className?: string }) {
  return (
    <section
      aria-labelledby="breathing-title"
      className={cn(
        "flex items-center gap-4 rounded-3xl border border-brand-edge bg-brand-soft p-4",
        className,
      )}
    >
      <span aria-hidden="true" className="relative flex size-[72px] shrink-0 items-center justify-center text-brand">
        <span className="wf-breathe absolute inset-0 rounded-full bg-brand-edge opacity-60" />
        <span className="wf-breathe absolute inset-3 rounded-full border-2 border-[var(--wf-light)] bg-card" />
        <Wind className="relative size-5" />
      </span>
      <div className="min-w-0">
        <h3 id="breathing-title" className="text-base font-extrabold leading-6 text-brand-ink">
          Thở cùng vòng tròn trong lúc chờ
        </h3>
        <p className="text-sm leading-5 text-brand-ink">
          Hít vào khi vòng nở 4 giây, thở ra khi vòng thu 6 giây. Thấy khó thở hơn thì dừng lại.
        </p>
      </div>
    </section>
  );
}
