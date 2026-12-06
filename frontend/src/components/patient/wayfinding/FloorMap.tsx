import type { CSSProperties } from "react";
import Link from "next/link";
import { Check, Siren, User } from "lucide-react";

import {
  JOURNEY_ROOMS,
  JOURNEY_STAGES,
  roomNumber,
  type JourneyStage,
  type JourneyStation,
  type StationState,
} from "@/lib/care-journey";
import { cn } from "@/lib/utils";

import { RoomIllustration, type RoomLook } from "./RoomIllustration";
import {
  FLOOR_MAP,
  FLOOR_PROGRESS,
  corridorCenter,
  floorPercent,
  standingStage,
} from "./wayfinding-model";

/** Lối cấp cứu tự khai: người bệnh thấy mình có dấu hiệu nguy hiểm. */
export const EMERGENCY_EXIT_HREF = "/home/emergency";

const STATE_LABEL: Record<StationState, string> = {
  done: "đã xong",
  current: "bạn đang ở đây",
  upcoming: "chưa tới",
};

interface FloorMapProps {
  stations: JourneyStation[];
  className?: string;
}

/**
 * Sơ đồ tầng của màn "Hôm nay": bốn phòng của lượt khám nối bằng vạch kẻ xanh
 * trên sàn, và một vạch đỏ rẽ ngay ở cửa vào ra lối cấp cứu.
 *
 * - Điện thoại và máy tính bảng: vạch đi zíc zắc từ cửa vào lên bốn phòng.
 *   Đoạn đã đi vẽ dần lên khi trang mở, phần còn lại có những chấm nhỏ trôi về
 *   phía trước, và một đốm sáng chạy từ phòng đang đứng tới phòng kế.
 * - Máy tính rộng: bốn ô phòng xếp ngang, mỗi ô một hình minh hoạ đang làm
 *   việc, hành lang có vạch phía dưới.
 *
 * Hai bản vẽ cùng nằm trong trang và đổi bằng CSS, nên không có lần dựng nào
 * lệch giữa máy chủ và trình duyệt. Bản đang ẩn (display: none) không tới
 * trình đọc màn hình; mỗi bản có danh sách phòng đọc được của riêng nó.
 */
export function FloorMap({ stations, className }: FloorMapProps) {
  const at = standingStage(stations);
  const complete = stations.length > 0 && stations.every((station) => station.state === "done");
  return (
    <section
      aria-labelledby="floor-map-title"
      className={cn(
        "wf-rise rounded-3xl border border-border bg-card p-2 shadow-[0_16px_32px_-28px_rgba(15,23,42,0.6)] xl:p-0",
        className,
      )}
    >
      <h2 id="floor-map-title" className="sr-only">
        Sơ đồ lượt khám hôm nay
      </h2>
      <FloorPath stations={stations} at={at} complete={complete} className="xl:hidden" />
      <FloorRooms stations={stations} at={at} complete={complete} className="hidden xl:block" />
    </section>
  );
}

interface VariantProps {
  stations: JourneyStation[];
  at: JourneyStage;
  complete: boolean;
  className?: string;
}

/** Danh sách phòng cho trình đọc màn hình: tên phòng, việc ở đó, trạng thái. */
function StationList({ stations }: { stations: JourneyStation[] }) {
  return (
    <ol className="sr-only">
      {stations.map((station) => (
        <li key={station.stage} aria-current={station.state === "current" ? "step" : undefined}>
          {JOURNEY_ROOMS[station.stage].room}: {station.title.toLowerCase()}, {STATE_LABEL[station.state]}
          {station.detail ? `. ${station.detail}.` : "."}
        </li>
      ))}
    </ol>
  );
}

// --- Điện thoại: vạch zíc zắc --------------------------------------------------

function FloorPath({ stations, at, complete, className }: VariantProps) {
  const traveled = FLOOR_PROGRESS[at];
  const guide = !complete && at < 4;
  return (
    <div className={className}>
      <StationList stations={stations} />
      <div className="wf-floor relative mx-auto aspect-[342/352] w-full max-w-[26rem] overflow-hidden rounded-2xl">
        <svg
          aria-hidden="true"
          viewBox={`0 0 ${FLOOR_MAP.width} ${FLOOR_MAP.height}`}
          fill="none"
          className="absolute inset-0 size-full"
        >
          <path
            d={FLOOR_MAP.emergency}
            stroke="currentColor"
            strokeWidth={12}
            strokeLinecap="round"
            className="text-rose-100 dark:text-rose-950"
          />
          <path
            d={FLOOR_MAP.emergency}
            stroke="currentColor"
            strokeWidth={4}
            strokeLinecap="round"
            strokeDasharray="8 4"
            className="wf-flow text-rose-600 dark:text-rose-500"
          />
          <path
            d={FLOOR_MAP.route}
            stroke="currentColor"
            strokeWidth={14}
            strokeLinecap="round"
            strokeLinejoin="round"
            className="text-muted"
          />
          <path
            d={FLOOR_MAP.route}
            stroke="currentColor"
            strokeWidth={3}
            strokeLinecap="round"
            strokeDasharray="1 11"
            className="wf-flow-slow text-slate-400 dark:text-slate-500"
          />
          <path
            d={FLOOR_MAP.route}
            pathLength={100}
            stroke="currentColor"
            strokeWidth={6}
            strokeLinecap="round"
            strokeLinejoin="round"
            className="wf-draw text-brand"
            style={{ strokeDasharray: `${traveled} 100` }}
          />
          {guide && (
            <g
              className="wf-mo"
              style={
                {
                  "--wf-from": `${-FLOOR_PROGRESS[at]}`,
                  "--wf-to": `${-FLOOR_PROGRESS[(at + 1) as JourneyStage]}`,
                } as CSSProperties
              }
            >
              <path
                d={FLOOR_MAP.route}
                pathLength={100}
                stroke="var(--wf-glow)"
                strokeWidth={26}
                strokeLinecap="round"
                className="wf-guide"
              />
              <path
                d={FLOOR_MAP.route}
                pathLength={100}
                stroke="var(--wf-light)"
                strokeWidth={12}
                strokeLinecap="round"
                className="wf-guide"
              />
            </g>
          )}
          <circle cx={FLOOR_MAP.entrance.x} cy={FLOOR_MAP.entrance.y} r={8} className="fill-foreground" />
          <circle cx={FLOOR_MAP.entrance.x} cy={FLOOR_MAP.entrance.y} r={3} className="fill-card" />
        </svg>

        {JOURNEY_STAGES.map((stage, index) => {
          const point = FLOOR_MAP.stations[stage];
          const look: RoomLook = stage < at ? "done" : stage === at ? "current" : "upcoming";
          return (
            <span
              key={stage}
              aria-hidden="true"
              className="absolute size-8 -translate-x-1/2 -translate-y-1/2"
              style={{ left: floorPercent(point.x, "x"), top: floorPercent(point.y, "y") }}
            >
              {look === "current" && (
                <span
                  className="wf-mo wf-ring absolute inset-0 rounded-full bg-[var(--wf-light)]"
                  style={{ animationDelay: "1.2s" }}
                />
              )}
              <span
                className={cn(
                  "wf-pop relative flex size-8 items-center justify-center rounded-full text-sm font-extrabold",
                  look === "done" && "border-2 border-brand bg-brand text-brand-foreground",
                  look === "current" && "border-[3px] border-brand bg-card text-brand",
                  look === "upcoming" && "border-2 border-slate-300 bg-card text-muted-foreground dark:border-slate-600",
                )}
                style={{ animationDelay: `${0.15 + index * 0.15}s` }}
              >
                {look === "done" && <Check className="size-4" strokeWidth={3} />}
                {look === "current" && <User className="size-4" strokeWidth={2.5} />}
                {look === "upcoming" && stage}
              </span>
            </span>
          );
        })}

        {JOURNEY_STAGES.map((stage, index) => {
          const point = FLOOR_MAP.stations[stage];
          const onLeft = point.x < FLOOR_MAP.width / 2;
          const isHere = stage === at;
          const inset = floorPercent(FLOOR_MAP.labelInset, "x");
          return (
            <div
              key={stage}
              aria-hidden="true"
              className={cn(
                "wf-rise absolute flex h-12 -translate-y-1/2 flex-col justify-center",
                onLeft ? "text-left" : "text-right",
              )}
              style={{
                top: floorPercent(point.y, "y"),
                left: onLeft ? inset : undefined,
                right: onLeft ? undefined : inset,
                width: floorPercent(FLOOR_MAP.labelWidth, "x"),
                animationDelay: `${0.3 + index * 0.15}s`,
              }}
            >
              <span
                className={cn(
                  "text-base font-bold leading-6",
                  stage <= at ? "text-foreground" : "text-muted-foreground",
                )}
              >
                {JOURNEY_ROOMS[stage].room}
              </span>
              <span
                className={cn(
                  "text-sm leading-5",
                  isHere ? "font-bold text-brand" : "font-normal text-muted-foreground",
                )}
              >
                {isHere ? "Bạn đang ở đây" : stations.find((station) => station.stage === stage)?.title}
              </span>
            </div>
          );
        })}

        <span aria-hidden="true" className="absolute bottom-1 left-[4.68%] text-sm font-bold leading-5 text-foreground">
          Cửa vào
        </span>
        {/* Nút nằm ngay cuối vạch đỏ, căn giữa theo chiều dọc với vạch. */}
        <EmergencyLink
          label="Cấp cứu 24/7"
          className="absolute right-[4.68%] -translate-y-1/2"
          style={{ top: floorPercent(FLOOR_MAP.entrance.y, "y") }}
        />
      </div>

      <div className="flex flex-wrap justify-center gap-x-4 gap-y-2 px-2 pb-2 pt-2 text-sm leading-5 text-muted-foreground">
        <span className="flex items-center gap-2">
          <span aria-hidden="true" className="h-1.5 w-6 rounded-full bg-brand" />
          Lượt khám của bạn
        </span>
        <span className="flex items-center gap-2">
          <span aria-hidden="true" className="h-1.5 w-6 rounded-full bg-rose-600 dark:bg-rose-500" />
          Lối cấp cứu
        </span>
      </div>
    </div>
  );
}

function EmergencyLink({ label, className, style }: { label: string; className?: string; style?: CSSProperties }) {
  return (
    <Link
      href={EMERGENCY_EXIT_HREF}
      style={style}
      className={cn(
        "inline-flex min-h-11 shrink-0 items-center gap-2 rounded-full bg-rose-600 px-4 text-sm font-extrabold text-white shadow-[0_8px_18px_-10px_rgba(225,29,72,0.9)] transition-colors duration-[180ms] hover:bg-rose-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 focus-visible:ring-offset-2 focus-visible:ring-offset-card",
        className,
      )}
    >
      <Siren className="size-4" strokeWidth={2.5} aria-hidden="true" />
      {label}
    </Link>
  );
}

// --- Máy tính: bốn phòng và hành lang ----------------------------------------------

function stateText(stage: JourneyStage, at: JourneyStage, complete: boolean): string {
  if (stage === at) return "Bạn đang ở đây";
  if (stage < at || complete) return "Đã xong";
  if (stage === at + 1) return "Tiếp theo";
  return stage === 4 ? "Sau cùng" : "Sau đó";
}

function FloorRooms({ stations, at, complete, className }: VariantProps) {
  const beckon = !complete && at < 4;
  return (
    <div className={cn("wf-floor rounded-3xl p-8", className)}>
      <ol className="grid grid-cols-4 gap-6">
        {stations.map((station, index) => {
          const stage = station.stage;
          const look: RoomLook = stage < at ? "done" : stage === at ? "current" : "upcoming";
          const reached = stage <= at;
          return (
            <li
              key={stage}
              aria-current={look === "current" ? "step" : undefined}
              className={cn(
                "wf-rise flex flex-col gap-4 rounded-[20px] border bg-card p-4",
                look === "current"
                  ? "border-brand shadow-[0_16px_32px_-20px_rgba(15,118,110,0.55)] ring-1 ring-brand"
                  : "border-border",
              )}
              style={{ animationDelay: `${0.1 + index * 0.15}s` }}
            >
              <div className="flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className={cn(
                    "flex h-8 min-w-8 items-center justify-center rounded-lg px-2 text-sm font-extrabold",
                    reached ? "bg-brand text-brand-foreground" : "bg-muted text-foreground",
                  )}
                >
                  {roomNumber(stage)}
                </span>
                <span
                  className={cn(
                    "text-sm",
                    look === "current" && "font-extrabold text-brand",
                    look === "done" && "font-bold text-emerald-700 dark:text-emerald-400",
                    look === "upcoming" && "font-semibold text-muted-foreground",
                  )}
                >
                  {stateText(stage, at, complete)}
                </span>
              </div>
              <RoomIllustration stage={stage} look={look} />
              <div>
                <h3 className="text-base font-extrabold leading-6 text-foreground">{JOURNEY_ROOMS[stage].room}</h3>
                <p className="text-sm leading-5 text-muted-foreground">{station.title}</p>
                {station.detail && <span className="sr-only">. {station.detail}.</span>}
              </div>
            </li>
          );
        })}
      </ol>

      <div aria-hidden="true" className="relative mt-2 grid h-[72px] grid-cols-4 gap-6">
        <span className="wf-track absolute left-0 top-[21px] h-0.5" style={{ right: "calc((100% - 72px) / 8)" }} />
        <span
          className="wf-grow-x absolute left-0 top-[19px] h-1.5 rounded-full bg-brand"
          style={{ width: corridorCenter(at - 1) }}
        />
        <span className="wf-track-down-rose absolute left-0 top-[22px] h-[58px] w-1" />
        {beckon && (
          <span
            className="wf-mo wf-beckon absolute top-4 -ml-1.5 size-3 rounded-full bg-[var(--wf-light)] shadow-[0_0_0_4px_var(--wf-glow),0_0_14px_2px_var(--wf-glow)]"
            style={{ "--wf-from": corridorCenter(at - 1), "--wf-to": corridorCenter(at) } as CSSProperties}
          />
        )}
        <span className="absolute left-4 top-10 text-sm font-bold leading-5 text-foreground">Cửa vào</span>
        {JOURNEY_STAGES.map((stage) => (
          <div key={stage} className="flex justify-center">
            <CorridorNode stage={stage} at={at} />
          </div>
        ))}
      </div>

      <div className="mt-2 flex items-center gap-4">
        <span aria-hidden="true" className="wf-march-rose h-1 min-w-12 flex-1 rounded-full" />
        <EmergencyLink label="Lối cấp cứu 24/7" />
      </div>
    </div>
  );
}

function CorridorNode({ stage, at }: { stage: JourneyStage; at: JourneyStage }) {
  if (stage < at) {
    return (
      <span
        className="wf-pop flex size-10 items-center justify-center rounded-full bg-brand text-brand-foreground"
        style={{ animationDelay: `${0.3 + stage * 0.15}s` }}
      >
        <Check className="size-[18px]" strokeWidth={3} />
      </span>
    );
  }
  if (stage === at) {
    return (
      <span className="relative size-10">
        <span className="wf-mo wf-ring absolute inset-0 rounded-full bg-[var(--wf-light)]" style={{ animationDelay: "1.4s" }} />
        <span
          className="wf-pop relative flex size-10 items-center justify-center rounded-full bg-brand text-brand-foreground shadow-[0_8px_16px_-8px_rgba(15,23,42,0.6)]"
          style={{ animationDelay: "1.2s" }}
        >
          <User className="size-[18px]" strokeWidth={2.5} />
        </span>
      </span>
    );
  }
  return (
    <span className="flex size-10 items-center justify-center rounded-full border-2 border-slate-300 bg-card text-base font-extrabold text-muted-foreground dark:border-slate-600">
      {stage}
    </span>
  );
}
