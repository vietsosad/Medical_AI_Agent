"use client";

import { Check } from "lucide-react";
import { motion } from "framer-motion";

import type { JourneyStation } from "@/lib/care-journey";
import { DURATION, EASE_OUT } from "@/lib/motion";
import { cn } from "@/lib/utils";

const STATE_LABEL: Record<JourneyStation["state"], string> = {
  done: "đã xong",
  current: "bạn đang ở đây",
  upcoming: "chưa tới",
};

interface CareJourneyTrackProps {
  stations: JourneyStation[];
  /** Phần trăm quãng nối đã đi, từ `journeyProgress`. */
  progress: number;
  complete?: boolean;
  className?: string;
}

/**
 * Thanh hành trình bốn trạm cỡ lớn cho màn "Hôm nay". Đường nối đứt nét là cả
 * hành trình; đoạn tô đặc là phần đã đi; một chấm nhỏ đi lặp từ trạm hiện tại
 * tới trạm kế tiếp. Trạm hiện tại có vòng sáng chậm. Trên điện thoại chỉ hiện
 * tên ngắn của trạm để bốn cột vẫn vừa một hàng.
 */
export function CareJourneyTrack({ stations, progress, complete = false, className }: CareJourneyTrackProps) {
  const current = stations.find((station) => station.state === "current");
  const travelLeft = current && current.stage < 4 && !complete ? 12.5 + (current.stage - 1) * 25 : null;

  return (
    <ol aria-label="Bốn bước của hành trình chăm sóc" className={cn("relative grid grid-cols-4 gap-2", className)}>
      <li
        aria-hidden="true"
        className="pointer-events-none absolute left-[12.5%] right-[12.5%] top-6 h-0.5"
        style={{ backgroundImage: "repeating-linear-gradient(90deg, var(--brand-edge) 0 8px, transparent 8px 14px)" }}
      />
      <motion.li
        aria-hidden="true"
        className="pointer-events-none absolute left-[12.5%] top-6 h-0.5 rounded-full bg-brand"
        initial={{ width: 0 }}
        animate={{ width: `${progress * 0.75}%` }}
        transition={{ duration: DURATION.slow, ease: EASE_OUT, delay: 0.2 }}
      />
      {travelLeft !== null && (
        <li aria-hidden="true" className="pointer-events-none absolute top-[19px] h-3 w-1/4" style={{ left: `${travelLeft}%` }}>
          <span className="journey-travel absolute top-0 -ml-1.5 size-3 rounded-full bg-brand shadow-[0_0_0_4px_var(--brand-soft)]" />
        </li>
      )}
      {stations.map((station) => (
        <li
          key={station.stage}
          aria-current={station.state === "current" ? "step" : undefined}
          className="relative flex flex-col items-center gap-4 px-1 text-center"
        >
          <StationDot station={station} />
          <span className="flex flex-col gap-1">
            <span className="text-sm font-semibold leading-5 text-foreground sm:text-base sm:leading-6">
              <span className="sm:hidden">{station.short}</span>
              <span className="hidden sm:inline">{station.title}</span>
            </span>
            {station.detail && (
              <span className="hidden text-sm leading-5 text-muted-foreground sm:block">{station.detail}</span>
            )}
            <span className="sr-only">, {STATE_LABEL[station.state]}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

function StationDot({ station }: { station: JourneyStation }) {
  if (station.state === "done") {
    return (
      <span className="relative z-10 flex size-12 items-center justify-center rounded-full bg-brand text-brand-foreground">
        <Check className="size-6" strokeWidth={2.6} aria-hidden="true" />
      </span>
    );
  }
  if (station.state === "current") {
    return (
      <span className="relative z-10 size-12">
        <span aria-hidden="true" className="journey-halo absolute inset-0 rounded-full bg-brand-edge" />
        <span className="absolute inset-0 flex items-center justify-center rounded-full border-2 border-brand bg-card text-lg font-bold text-brand">
          {station.stage}
        </span>
      </span>
    );
  }
  return (
    <span className="relative z-10 flex size-12 items-center justify-center rounded-full border-2 border-dashed border-border bg-card text-base font-semibold text-muted-foreground">
      {station.stage}
    </span>
  );
}
