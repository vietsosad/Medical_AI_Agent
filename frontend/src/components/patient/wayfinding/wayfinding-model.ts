/**
 * Hình học của "vạch dẫn đường": lượt khám vẽ như lối đi trong viện, bốn
 * phòng nối nhau bằng một vạch kẻ trên sàn. File này chỉ tính vị trí (hàm
 * thuần, không đọc DOM) để dải trạm, sơ đồ tầng và hành lang trên máy tính
 * luôn đặt người bệnh ở cùng một chỗ.
 */
import { JOURNEY_STAGES, type JourneyStage, type JourneyStation, type StationState } from "@/lib/care-journey";

/** Tâm của trạm trên dải bốn cột đều nhau, phần trăm chiều ngang. */
export function stationLeft(stage: JourneyStage): number {
  return 12.5 + (stage - 1) * 25;
}

/**
 * Trạm người bệnh đang đứng: trạm "current", hoặc trạm cuối khi cả bốn trạm
 * đã xong (điều dưỡng đã chốt, kết quả đang chờ ở quầy).
 */
export function standingStage(stations: readonly JourneyStation[]): JourneyStage {
  const current = stations.find((station) => station.state === "current");
  if (current) return current.stage;
  return stations.length > 0 && stations.every((station) => station.state === "done") ? 4 : 1;
}

export type BandNodeLook = "done" | "current" | "upcoming" | "alert" | "skipped";

export interface BandNode {
  stage: JourneyStage;
  look: BandNodeLook;
  /** Trạng thái thật của trạm, cho dòng đọc của trình đọc màn hình. */
  state: StationState;
}

export interface BandFootprint {
  key: string;
  left: number;
  /** Dấu chân so le trên và dưới vạch như bước chân thật. */
  low: boolean;
  delay: number;
}

export interface BandLayout {
  at: JourneyStage;
  complete: boolean;
  emergency: boolean;
  /** Đoạn vạch đã đi, phần trăm của cả dải (tính từ tâm trạm đầu). */
  fill: number;
  /** Lúc trang mở, đoạn vạch mọc từ đây tới `fill`. */
  fillFrom: number;
  walker: number;
  /** Lúc trang mở, hình người đi từ đây tới `walker`. */
  walkerFrom: number;
  nodes: BandNode[];
  prints: BandFootprint[];
  /** Đốm sáng "mời đi tiếp" chạy từ trạm đang đứng tới trạm kế; null khi đã tới nơi. */
  beckon: { from: number; to: number } | null;
}

/** Thời gian hình người đi hết một chặng khi trang mở, giây (khớp `.wf-walk`). */
export const WALK_SECONDS = 0.9;
/** Hình người chờ trang dựng xong rồi mới bước, giây. */
export const WALK_DELAY_SECONDS = 0.3;

/**
 * Bố cục dải trạm. Lối cấp cứu rẽ ra trước quầy kết quả: người bệnh dừng ở
 * trạm đang đứng (tối đa trạm 3), trạm cuối thành "Cấp cứu", các trạm ở giữa
 * bị bỏ qua và vạch đỏ nối thẳng tới đó.
 */
export function bandLayout(stations: readonly JourneyStation[], emergency = false): BandLayout {
  const complete = stations.length > 0 && stations.every((station) => station.state === "done");
  const reached = standingStage(stations);
  const at = (emergency ? Math.min(reached, 3) : reached) as JourneyStage;
  const stateOf = (stage: JourneyStage): StationState =>
    stations.find((station) => station.stage === stage)?.state ?? "upcoming";

  const nodes: BandNode[] = JOURNEY_STAGES.map((stage) => {
    let look: BandNodeLook;
    if (emergency && stage === 4) look = "alert";
    else if (emergency && stage > at) look = "skipped";
    else if (stage < at) look = "done";
    else if (stage === at) look = "current";
    else look = "upcoming";
    return { stage, look, state: stateOf(stage) };
  });

  const prints: BandFootprint[] = [];
  for (let segment = 1; segment < at; segment += 1) {
    const latest = segment === at - 1;
    [0.3, 0.5, 0.7].forEach((fraction, step) => {
      prints.push({
        key: `${segment}-${step}`,
        left: 12.5 + (segment - 1 + fraction) * 25,
        low: step === 1,
        // Chặng vừa đi in dấu theo nhịp bước; các chặng cũ hiện gần như ngay.
        delay: latest ? WALK_DELAY_SECONDS + fraction * WALK_SECONDS : 0.1 + step * 0.06,
      });
    });
  }

  const walker = stationLeft(at);
  const fill = emergency ? 75 : (at - 1) * 25;
  return {
    at,
    complete,
    emergency,
    fill,
    fillFrom: emergency ? (at - 1) * 25 : Math.max(0, fill - 25),
    walker,
    walkerFrom: emergency ? walker : Math.max(0, walker - 25),
    nodes,
    prints,
    beckon: emergency
      ? { from: walker, to: stationLeft(4) }
      : at < 4
        ? { from: walker, to: stationLeft((at + 1) as JourneyStage) }
        : null,
  };
}

// --- Sơ đồ tầng (điện thoại) -------------------------------------------------

/**
 * Sơ đồ tầng vẽ trong hệ toạ độ 342 × 352 rồi co giãn theo bề ngang thẻ. Vạch
 * đi zíc zắc từ cửa vào lên bốn phòng; vạch đỏ rẽ ngang ngay ở cửa ra lối cấp
 * cứu.
 */
export const FLOOR_MAP = {
  width: 342,
  height: 352,
  route:
    "M48 320V240Q48 228 60 228H282Q294 228 294 216V168Q294 156 282 156H60Q48 156 48 144V96Q48 84 60 84H282Q294 84 294 72V48",
  emergency: "M48 320H180",
  entrance: { x: 48, y: 320 },
  stations: {
    1: { x: 48, y: 264 },
    2: { x: 294, y: 192 },
    3: { x: 48, y: 120 },
    4: { x: 294, y: 48 },
  } satisfies Record<JourneyStage, { x: number; y: number }>,
  /** Nhãn phòng cách mép sơ đồ một khoảng cố định, phía đối diện với trạm. */
  labelInset: 72,
  labelWidth: 200,
} as const;

/**
 * Phần trăm chiều dài vạch (pathLength = 100) từ cửa vào tới từng trạm. Đo
 * trên chính đường `FLOOR_MAP.route`: 56, 365, 674 và 983 đơn vị.
 */
export const FLOOR_PROGRESS: Record<0 | JourneyStage, number> = { 0: 0, 1: 5.7, 2: 37.1, 3: 68.6, 4: 100 };

/** Toạ độ trong sơ đồ đổi ra phần trăm để đặt chữ và nút lên trên SVG. */
export function floorPercent(value: number, axis: "x" | "y"): string {
  const size = axis === "x" ? FLOOR_MAP.width : FLOOR_MAP.height;
  return `${((value / size) * 100).toFixed(2)}%`;
}

// --- Hành lang (máy tính) ---------------------------------------------------

/** Khe giữa bốn phòng trên máy tính, px (gap-6). */
export const CORRIDOR_GAP_PX = 24;

/** Tâm cột `index` (0 đến 3) của lưới bốn phòng, dạng calc() để đặt vạch. */
export function corridorCenter(index: number): string {
  const gaps = CORRIDOR_GAP_PX * 3;
  return `calc((100% - ${gaps}px) * ${2 * index + 1} / 8 + ${CORRIDOR_GAP_PX * index}px)`;
}
