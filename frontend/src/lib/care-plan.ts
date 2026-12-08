/**
 * "Kế hoạch của bạn" và "Theo dõi sau kết quả": biến mức ưu tiên điều dưỡng
 * đã chốt thành việc cụ thể, và quyết định khi nào hỏi lại người bệnh.
 *
 * Hàm thuần, không gọi API. Mọi câu chữ ở đây là hướng dẫn hành chính (đi đâu,
 * mang gì, nói gì ở quầy) và dấu hiệu phải quay lại: không chẩn đoán, không
 * gợi ý thuốc, không thêm mốc thời gian lâm sàng ngoài ý nghĩa mức ESI đã duyệt
 * (SimpleEsiResultCard).
 */
import { parseDate } from "@/components/patient/history-model";
import type { EsiLevel } from "@/types/clinical-history";
import type { FollowUpCareSetting, FollowUpStatus, SimpleFollowUpDTO } from "@/types/simple-follow-up";
import type { SimpleTriageSessionSummaryDTO } from "@/types/simple-triage";

export type CarePlanTone = "emergency" | "urgent" | "soon" | "routine";

export interface ChecklistItem {
  key: "id-card" | "insurance" | "medications" | "records" | "summary";
  label: string;
  /** Dòng phụ, ví dụ danh sách thuốc lấy từ hồ sơ. */
  detail?: string;
}

export interface CarePlan {
  esi: EsiLevel;
  tone: CarePlanTone;
  /** Việc 1: đi đâu. */
  goTitle: string;
  goDetail: string;
  /** Có thẻ "Cơ sở y tế gần bạn" ngay phía trên để dẫn tới (ESI 1-3). */
  pointsToFacilities: boolean;
  /** Việc 2. */
  checklistTitle: string;
  checklist: ChecklistItem[];
  /** Việc 3: câu nói ở quầy tiếp đón, kèm mã ca. */
  deskScript: string;
  caseCode: string;
  /** Tiêu đề khối dấu hiệu nguy hiểm. */
  returnTitle: string;
}

const GO_BY_ESI: Record<EsiLevel, { title: string; detail: string; tone: CarePlanTone }> = {
  1: {
    title: "Gọi 115 hoặc đến khoa cấp cứu ngay",
    detail: "Không tự lái xe. Nhờ người ở cạnh đi cùng hoặc chờ xe cấp cứu.",
    tone: "emergency",
  },
  2: {
    title: "Đến khoa cấp cứu càng sớm càng tốt",
    detail: "Nhờ người thân đưa đi, không tự lái xe. Nếu tình trạng nặng lên trên đường, gọi 115.",
    tone: "urgent",
  },
  3: {
    title: "Đến cơ sở y tế sớm",
    detail: "Chọn nơi có thể làm xét nghiệm, chụp chiếu. Nếu chưa biết đi đâu, xem các cơ sở gần bạn ở phía trên.",
    tone: "soon",
  },
  4: {
    title: "Khám theo lịch thông thường",
    detail: "Đặt lịch ở phòng khám hoặc bệnh viện bạn hay đến.",
    tone: "routine",
  },
  5: {
    title: "Tự theo dõi tại nhà",
    detail: "Khám định kỳ hoặc đặt lịch khám nếu triệu chứng kéo dài hay làm bạn lo lắng.",
    tone: "routine",
  },
};

/** Mã ca in trên phiếu và đọc ở quầy: 8 ký tự cuối, như đầu trang chi tiết. */
export function caseCodeOf(sessionId: string): string {
  return sessionId.slice(-8).toUpperCase();
}

function medicationDetail(medications: readonly string[] | null | undefined): string {
  const names = (medications ?? []).map((name) => name.trim()).filter(Boolean);
  if (!names.length) return "Vỏ thuốc hoặc đơn thuốc";
  return names.length > 4 ? `${names.slice(0, 4).join(" · ")} và ${names.length - 4} thuốc khác` : names.join(" · ");
}

export function carePlanFor(
  esi: EsiLevel,
  sessionId: string,
  medications?: readonly string[] | null,
): CarePlan {
  const go = GO_BY_ESI[esi];
  const caseCode = caseCodeOf(sessionId);
  return {
    esi,
    tone: go.tone,
    goTitle: go.title,
    goDetail: go.detail,
    pointsToFacilities: esi <= 3,
    // Ca khẩn: giấy tờ là việc phụ, không được làm chậm việc đi.
    checklistTitle: esi <= 2 ? "Nếu kịp, mang theo" : "Mang theo khi đi khám",
    checklist: [
      { key: "id-card", label: "Căn cước công dân hoặc giấy tờ tùy thân" },
      { key: "insurance", label: "Thẻ bảo hiểm y tế (hoặc ứng dụng VssID)" },
      { key: "medications", label: "Thuốc đang dùng", detail: medicationDetail(medications) },
      { key: "records", label: "Kết quả khám, xét nghiệm, phim chụp cũ" },
      { key: "summary", label: "Phiếu tóm tắt sàng lọc (PDF)" },
    ],
    deskScript: `Tôi đã sàng lọc trực tuyến, điều dưỡng xếp mức ưu tiên ${esi}. Mã ca của tôi là:`,
    caseCode,
    returnTitle: esi <= 2 ? "Trên đường đi, gọi 115 ngay nếu" : "Gọi 115 hoặc đến cấp cứu ngay nếu",
  };
}

/**
 * Dấu hiệu phải quay lại/gọi 115, cùng bộ với lối cấp cứu tự khai
 * (EmergencyExit). Chung cho mọi mức: đây là dấu hiệu, không phải chẩn đoán.
 */
export const RETURN_NOW_SIGNS = [
  { key: "chest", text: "Đau ngực, khó thở dữ dội" },
  { key: "stroke", text: "Yếu liệt nửa người, méo miệng, nói khó" },
  { key: "conscious", text: "Co giật, ngất, lơ mơ khó đánh thức" },
  { key: "bleeding", text: "Chảy máu không cầm được" },
  { key: "worse", text: "Tình trạng nặng lên rõ so với lúc khai báo" },
] as const;

// --- Theo dõi sau kết quả -------------------------------------------------

export const FOLLOW_UP_STATUS_LABEL: Record<FollowUpStatus, string> = {
  BETTER: "Đỡ hơn",
  SAME: "Vẫn như cũ",
  WORSE: "Nặng hơn",
  SOUGHT_CARE: "Đã đi khám",
};

export const FOLLOW_UP_STATUSES: readonly FollowUpStatus[] = ["BETTER", "SAME", "WORSE", "SOUGHT_CARE"];

export const CARE_SETTING_LABEL: Record<FollowUpCareSetting, string> = {
  CLINIC: "Phòng khám",
  EMERGENCY: "Khoa cấp cứu",
  ADMITTED: "Nhập viện",
};

export const CARE_SETTINGS: readonly FollowUpCareSetting[] = ["CLINIC", "EMERGENCY", "ADMITTED"];

/** Nhãn một lượt theo dõi: "Đã đi khám · Phòng khám". */
export function followUpLabel(status: FollowUpStatus, careSetting: FollowUpCareSetting | null): string {
  const base = FOLLOW_UP_STATUS_LABEL[status];
  return status === "SOUGHT_CARE" && careSetting ? `${base} · ${CARE_SETTING_LABEL[careSetting]}` : base;
}

/** Đã hỏi trong khoảng này thì màn "Hôm nay" không nhắc lại: một lần mỗi ngày là đủ. */
const PROMPT_QUIET_MS = 20 * 60 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;
const MINUTE_MS = 60 * 1000;

/**
 * Mốc mở cửa sổ theo dõi, làm tròn xuống đầu phút để cùng lưới với đồng hồ
 * phút của giao diện (`useMinuteClock`). Không làm tròn thì trong phút đầu của
 * mỗi ngày mới, lượt vừa gửi đã sang ô mới mà "hôm nay" vẫn đứng ở ô cũ.
 */
function windowStartMs(ms: number): number {
  return Math.floor(ms / MINUTE_MS) * MINUTE_MS;
}

type PromptSource = Pick<
  SimpleTriageSessionSummaryDTO,
  "session_id" | "reviewed_at" | "follow_up_open" | "last_follow_up_at" | "follow_up_closes_at"
>;

/**
 * Ca nên nhắc "Hôm nay bạn thấy thế nào?": ca mới chốt gần nhất còn mở theo
 * dõi, và chưa cập nhật trong gần một ngày. Không có thì null.
 */
export function followUpPromptSession<T extends PromptSource>(sessions: readonly T[], now: number): T | null {
  const candidates = sessions
    .filter((session) => session.follow_up_open)
    .filter((session) => {
      const last = parseDate(session.last_follow_up_at);
      return !last || now - last.getTime() >= PROMPT_QUIET_MS;
    })
    .sort((a, b) => (parseDate(b.reviewed_at)?.getTime() ?? 0) - (parseDate(a.reviewed_at)?.getTime() ?? 0));
  return candidates[0] ?? null;
}

/** "Ngày 3/14": ngày thứ mấy của cửa sổ theo dõi, tính từ lúc điều dưỡng chốt. */
export function followUpDay(
  session: Pick<SimpleTriageSessionSummaryDTO, "reviewed_at" | "follow_up_closes_at">,
  now: number,
): { day: number; total: number } | null {
  const start = parseDate(session.reviewed_at);
  const end = parseDate(session.follow_up_closes_at);
  if (!start || !end) return null;
  const total = Math.round((end.getTime() - start.getTime()) / DAY_MS);
  const day = Math.min(total, Math.max(1, Math.floor((now - windowStartMs(start.getTime())) / DAY_MS) + 1));
  return { day, total };
}

export interface FollowUpDaySlot {
  /** Ngày thứ mấy trong cửa sổ, đếm từ 1. */
  day: number;
  /** Lượt mới nhất trong ngày đó, null nếu ngày đó chưa cập nhật. */
  status: FollowUpStatus | null;
  /** Có lượt nào trong ngày trúng sàng lọc cấp cứu. */
  flagged: boolean;
  today: boolean;
}

/**
 * Dải 14 ô của cửa sổ theo dõi, mỗi ô một ngày tính từ lúc điều dưỡng chốt
 * (`closes_at` lùi `windowDays` ngày). Ô lấy lượt mới nhất của ngày; ô có lượt
 * trúng sàng lọc giữ cờ dù sau đó người bệnh báo đỡ hơn.
 */
export function followUpStrip(
  history: readonly Pick<SimpleFollowUpDTO, "status" | "flagged" | "created_at">[],
  closesAt: Date,
  windowDays: number,
  now: number,
): FollowUpDaySlot[] {
  const days = Math.max(0, Math.round(windowDays));
  const start = windowStartMs(closesAt.getTime() - days * DAY_MS);
  const slots: FollowUpDaySlot[] = Array.from({ length: days }, (_, index) => ({
    day: index + 1,
    status: null,
    flagged: false,
    today: false,
  }));
  const oldestFirst = [...history].sort(
    (a, b) => (parseDate(a.created_at)?.getTime() ?? 0) - (parseDate(b.created_at)?.getTime() ?? 0),
  );
  for (const item of oldestFirst) {
    const at = parseDate(item.created_at);
    if (!at) continue;
    const index = Math.floor((at.getTime() - start) / DAY_MS);
    if (index < 0 || index >= days) continue;
    slots[index] = { ...slots[index], status: item.status, flagged: slots[index].flagged || item.flagged };
  }
  const todayIndex = Math.floor((now - start) / DAY_MS);
  if (todayIndex >= 0 && todayIndex < days) slots[todayIndex] = { ...slots[todayIndex], today: true };
  return slots;
}
