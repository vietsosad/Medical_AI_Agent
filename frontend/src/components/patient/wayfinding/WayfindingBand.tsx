import type { CSSProperties } from "react";
import { Check, Siren, TriangleAlert, User } from "lucide-react";

import { JOURNEY_ROOMS, type JourneyStation, type StationState } from "@/lib/care-journey";
import { cn } from "@/lib/utils";

import { bandLayout, stationLeft, type BandFootprint, type BandNode } from "./wayfinding-model";

const STATE_LABEL: Record<StationState, string> = {
  done: "đã xong",
  current: "bạn đang ở đây",
  upcoming: "chưa tới",
};

interface WayfindingBandProps {
  stations: JourneyStation[];
  /** Ca đã rẽ sang lối cấp cứu: vạch chuyển đỏ, trạm cuối thành "Cấp cứu". */
  emergency?: boolean;
  /**
   * Có khung riêng (viền, nền, bo góc). Bỏ khung khi dải nằm sát mép một thẻ
   * khác, để không vẽ thẻ lồng trong thẻ; khi đó nơi đặt tự tô nền đỏ nếu cần.
   */
  framed?: boolean;
  className?: string;
}

/**
 * Dải "vạch dẫn đường" đặt trên đầu mỗi trạm của lượt khám. Vạch đứt là cả lối
 * đi, đoạn tô đặc là phần đã đi; khi trang mở, hình người bước từ trạm trước
 * tới trạm đang đứng, để lại dấu chân, rồi một đốm sáng chạy trước mời đi
 * tiếp. Đi hết bốn trạm thì vệt sáng lướt qua vạch ba lần rồi thôi.
 *
 * Ca có dấu hiệu nguy hiểm: vạch chuyển đỏ và nối thẳng tới trạm "Cấp cứu".
 * Dải không mang `role="alert"`: lời báo động thuộc về thẻ kết quả hoặc dải
 * gọi 115 của màn đó, dải chỉ cho biết lối đã rẽ.
 */
export function WayfindingBand({ stations, emergency = false, framed = true, className }: WayfindingBandProps) {
  const layout = bandLayout(stations, emergency);
  const current = stations.find((station) => station.state === "current");

  return (
    <nav
      aria-label={emergency ? "Hành trình chăm sóc, đã rẽ sang lối cấp cứu" : "Hành trình chăm sóc"}
      className={cn(
        "wf-sign-in",
        framed &&
          "rounded-2xl border px-2 pb-2 pt-4 transition-colors duration-500",
        framed &&
          (emergency
            ? "border-rose-200 bg-rose-50 dark:border-rose-900 dark:bg-rose-950/40"
            : "border-border bg-card"),
        className,
      )}
    >
      <div className="relative h-16">
        <span
          aria-hidden="true"
          className={cn("absolute left-[12.5%] right-[12.5%] top-[15px] h-0.5", emergency ? "wf-track-rose" : "wf-track")}
        />
        <span
          aria-hidden="true"
          className={cn(
            "wf-fill absolute left-[12.5%] top-[13px] h-1.5 overflow-hidden rounded-full",
            emergency ? "bg-rose-600 dark:bg-rose-500" : "bg-brand",
          )}
          style={{ width: `${layout.fill}%`, "--wf-fill-from": `${layout.fillFrom}%` } as CSSProperties}
        >
          {layout.complete && !emergency && (
            <span className="wf-mo wf-sweep absolute inset-y-0 left-0 w-[30%] rounded-full bg-white/80 blur-[2px]" />
          )}
        </span>
        {layout.prints.map((print) => (
          <Footprint key={print.key} print={print} emergency={emergency} />
        ))}
        {layout.beckon && (
          <span
            aria-hidden="true"
            className={cn(
              "wf-mo wf-beckon absolute top-2.5 -ml-1.5 size-3 rounded-full",
              emergency
                ? "bg-rose-600 shadow-[0_0_0_4px_var(--wf-rose-glow),0_0_12px_2px_var(--wf-rose-glow)]"
                : "bg-[var(--wf-light)] shadow-[0_0_0_4px_var(--wf-glow),0_0_12px_2px_var(--wf-glow)]",
            )}
            style={{ "--wf-from": `${layout.beckon.from}%`, "--wf-to": `${layout.beckon.to}%` } as CSSProperties}
          />
        )}

        <ol className="absolute inset-0">
          {layout.nodes.map((node) => (
            <BandStation key={node.stage} node={node} />
          ))}
        </ol>

        <span
          aria-hidden="true"
          className="wf-walk absolute top-0 -ml-4 size-8"
          style={{ left: `${layout.walker}%`, "--wf-walk-from": `${layout.walkerFrom}%` } as CSSProperties}
        >
          <span
            className={cn(
              "wf-mo wf-ring absolute inset-0 rounded-full",
              emergency ? "bg-rose-500" : "bg-[var(--wf-light)]",
            )}
            style={{ animationDelay: "1.2s" }}
          />
          <span
            className={cn(
              "relative flex size-8 items-center justify-center rounded-full shadow-[0_6px_14px_-6px_rgba(15,23,42,0.55)] transition-colors duration-400",
              emergency ? "bg-rose-600 text-white dark:bg-rose-500" : "bg-brand text-brand-foreground",
            )}
          >
            {emergency ? (
              <Siren className="size-4" strokeWidth={2.5} aria-hidden="true" />
            ) : (
              <User className="size-4" strokeWidth={2.5} aria-hidden="true" />
            )}
          </span>
        </span>
      </div>
      {current?.detail && <span className="sr-only">{current.detail}</span>}
    </nav>
  );
}

function BandStation({ node }: { node: BandNode }) {
  const { stage, look } = node;
  const label = look === "alert" ? "Cấp cứu" : JOURNEY_ROOMS[stage].place;
  return (
    <li
      aria-current={look === "current" ? "step" : undefined}
      aria-hidden={look === "skipped" ? true : undefined}
      className={cn(
        "absolute top-0 flex w-1/4 -translate-x-1/2 flex-col items-center gap-2 transition-opacity duration-400",
        look === "skipped" && "opacity-0",
      )}
      style={{ left: `${stationLeft(stage)}%` }}
    >
      <span
        className={cn(
          "relative flex size-8 items-center justify-center rounded-full border-2 text-sm font-extrabold transition-colors duration-400",
          look === "done" && "border-brand bg-brand text-brand-foreground",
          look === "current" && "border-brand bg-card text-brand",
          look === "upcoming" && "border-slate-300 bg-card text-muted-foreground dark:border-slate-600",
          look === "alert" && "border-rose-600 bg-rose-600 text-white dark:border-rose-500 dark:bg-rose-500",
          look === "skipped" && "border-transparent",
        )}
      >
        {look === "done" && <Check className="wf-tick size-4" strokeWidth={3} aria-hidden="true" />}
        {(look === "current" || look === "upcoming") && <span aria-hidden="true">{stage}</span>}
        {look === "alert" && (
          <>
            <span aria-hidden="true" className="wf-mo wf-ring absolute -inset-0.5 rounded-full bg-rose-500" />
            <TriangleAlert className="relative size-4" strokeWidth={2.5} aria-hidden="true" />
          </>
        )}
      </span>
      <span
        className={cn(
          "whitespace-nowrap text-sm leading-5",
          look === "done" && "font-semibold text-foreground",
          look === "current" && "font-bold text-brand",
          look === "upcoming" && "font-medium text-muted-foreground",
          look === "alert" && "font-extrabold text-rose-700 dark:text-rose-300",
        )}
      >
        {label}
        <span className="sr-only">
          {look === "alert" ? ", lối cấp cứu" : `, ${JOURNEY_ROOMS[stage].room.toLowerCase()}, ${STATE_LABEL[node.state]}`}
        </span>
      </span>
    </li>
  );
}

/** Dấu chân: gót và ngón, xoay theo hướng đi. Vẽ bằng vector, không dùng ký tự. */
function Footprint({ print, emergency }: { print: BandFootprint; emergency: boolean }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 12 12"
      className={cn(
        "wf-print absolute -ml-1.5 size-3 opacity-60",
        print.low ? "top-5" : "top-0",
        emergency ? "text-rose-600 dark:text-rose-400" : "text-brand",
      )}
      style={{ left: `${print.left}%`, animationDelay: `${print.delay}s` }}
    >
      <path d="M6 3.2c1.9 0 2.8 1.9 2.8 4.1S7.6 11 6 11 3.2 9.5 3.2 7.3 4.1 3.2 6 3.2Z" fill="currentColor" />
      <circle cx="6" cy="1.3" r="1.1" fill="currentColor" />
    </svg>
  );
}
