"use client";

import { Fragment } from "react";
import { Check } from "lucide-react";

import type { JourneyStation } from "@/lib/care-journey";
import { cn } from "@/lib/utils";

interface CareJourneyStripProps {
  stations: JourneyStation[];
  className?: string;
}

/**
 * Bản gọn của hành trình, đặt ngay dưới tiêu đề màn hội thoại và màn chi tiết
 * phiên: người bệnh luôn thấy mình đang ở trạm nào mà không phải rời màn. Tên
 * trạm chỉ hiện đầy đủ từ cỡ màn hình vừa; trên điện thoại chỉ trạm hiện tại
 * có tên.
 */
export function CareJourneyStrip({ stations, className }: CareJourneyStripProps) {
  const current = stations.find((station) => station.state === "current");
  return (
    <nav aria-label="Hành trình chăm sóc" className={cn("flex items-center gap-2", className)}>
      <ol className="flex w-full items-center gap-2">
        {stations.map((station, index) => (
          <Fragment key={station.stage}>
            <li
              aria-current={station.state === "current" ? "step" : undefined}
              className="flex shrink-0 items-center gap-2"
            >
              <StripDot station={station} />
              <span
                className={cn(
                  "text-sm leading-5",
                  station.state === "current" ? "font-bold text-foreground" : "font-medium text-muted-foreground",
                  station.state === "current" ? "inline" : "hidden md:inline",
                )}
              >
                {station.short}
              </span>
              {station.state !== "current" && <span className="sr-only md:hidden">{station.short}</span>}
            </li>
            {index < stations.length - 1 && (
              <li aria-hidden="true" className="h-0.5 min-w-4 flex-1 rounded-full bg-border">
                <span
                  className={cn(
                    "block h-full rounded-full bg-brand transition-[width] duration-700 ease-out",
                    station.state === "done" ? "w-full" : "w-0",
                  )}
                />
              </li>
            )}
          </Fragment>
        ))}
      </ol>
      {current?.detail && <span className="sr-only">{current.detail}</span>}
    </nav>
  );
}

function StripDot({ station }: { station: JourneyStation }) {
  if (station.state === "done") {
    return (
      <span className="flex size-6 items-center justify-center rounded-full bg-brand text-brand-foreground">
        <Check className="size-4" strokeWidth={3} aria-hidden="true" />
      </span>
    );
  }
  if (station.state === "current") {
    return (
      <span className="relative size-6">
        <span aria-hidden="true" className="journey-halo absolute inset-0 rounded-full bg-brand-edge" />
        <span className="absolute inset-0 flex items-center justify-center rounded-full border-2 border-brand bg-card text-sm font-bold text-brand">
          {station.stage}
        </span>
      </span>
    );
  }
  return (
    <span className="flex size-6 items-center justify-center rounded-full border-2 border-dashed border-border text-sm font-semibold text-muted-foreground">
      {station.stage}
    </span>
  );
}
