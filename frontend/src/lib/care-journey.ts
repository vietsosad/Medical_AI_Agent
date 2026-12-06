/**
 * Mô hình "hành trình chăm sóc" bốn trạm của người bệnh:
 * Khai báo sức khỏe → Trò chuyện với trợ lý → Điều dưỡng thẩm định → Kết quả.
 *
 * Mọi màn phía người bệnh (Hôm nay, hội thoại, lịch sử, hồ sơ) đọc trạm hiện
 * tại từ đây, nên một phiên không bao giờ bị hai màn hiểu theo hai cách. Hàm
 * thuần, không gọi API: dữ liệu đến từ các query đã có.
 */
import { sessionStatusKind, type SessionStatusKind } from "@/components/patient/history-model";
import type { ProfileResponseDTO } from "@/services/profile.service";
import type { SimpleTriageSessionSummaryDTO } from "@/types/simple-triage";

type Session = SimpleTriageSessionSummaryDTO;

export type JourneyStage = 1 | 2 | 3 | 4;
export type StationState = "done" | "current" | "upcoming";

export const JOURNEY_STAGES: readonly JourneyStage[] = [1, 2, 3, 4];

export const JOURNEY_TITLES: Record<JourneyStage, { title: string; short: string }> = {
  1: { title: "Khai báo sức khỏe", short: "Hồ sơ" },
  2: { title: "Trò chuyện với trợ lý", short: "Trò chuyện" },
  3: { title: "Điều dưỡng thẩm định", short: "Thẩm định" },
  4: { title: "Kết quả và hướng dẫn", short: "Kết quả" },
};

/**
 * Tên "phòng" của từng trạm khi lượt khám được vẽ như một lối đi trong viện
 * (components/patient/wayfinding): biển phòng dùng `room`, nhãn ngắn trên vạch
 * dẫn đường dùng `place`.
 */
export const JOURNEY_ROOMS: Record<JourneyStage, { room: string; place: string }> = {
  1: { room: "Quầy tiếp đón", place: "Tiếp đón" },
  2: { room: "Phòng sàng lọc", place: "Sàng lọc" },
  3: { room: "Phòng điều dưỡng", place: "Thẩm định" },
  4: { room: "Quầy kết quả", place: "Kết quả" },
};

/** Số in trên biển phòng: "01" đến "04". */
export function roomNumber(stage: JourneyStage): string {
  return String(stage).padStart(2, "0");
}

export interface JourneyStation {
  stage: JourneyStage;
  title: string;
  short: string;
  detail: string;
  state: StationState;
}

/**
 * Trạm của một phiên đã có. Phiên đang hỏi hoặc đã dừng giữa chừng vẫn ở trạm
 * trò chuyện; phiên đã xong mà chưa có quyết định đang ở trạm thẩm định.
 */
export function stageOfSession(kind: SessionStatusKind): JourneyStage {
  switch (kind) {
    case "IN_PROGRESS":
    case "STOPPED":
      return 2;
    case "AWAITING_NURSE":
      return 3;
    case "CONFIRMED":
    case "ADJUSTED":
      return 4;
  }
}

/**
 * Trạng thái từng trạm. `complete` nghĩa là đã tới trạm cuối và trạm cuối
 * cũng đã xong (điều dưỡng đã chốt), nên cả bốn trạm đều tô kín.
 */
export function journeyStations(
  stage: JourneyStage,
  details: Partial<Record<JourneyStage, string>> = {},
  complete = false,
): JourneyStation[] {
  return JOURNEY_STAGES.map((s) => ({
    stage: s,
    title: JOURNEY_TITLES[s].title,
    short: JOURNEY_TITLES[s].short,
    detail: details[s] ?? "",
    state: complete || s < stage ? "done" : s === stage ? "current" : "upcoming",
  }));
}

/** Phần trăm quãng đường đã đi trên thanh nối giữa trạm đầu và trạm cuối. */
export function journeyProgress(stage: JourneyStage, complete = false): number {
  if (complete) return 100;
  return ((stage - 1) / (JOURNEY_STAGES.length - 1)) * 100;
}

// --- Độ đầy đủ của hồ sơ -------------------------------------------------

export type CompletenessKey = "basic" | "blood" | "history" | "allergy" | "contact";

export interface CompletenessItem {
  key: CompletenessKey;
  label: string;
  done: boolean;
}

export interface ProfileCompleteness {
  items: CompletenessItem[];
  done: number;
  total: number;
  percent: number;
  missing: CompletenessItem[];
}

type CompletenessSource = Pick<
  ProfileResponseDTO,
  | "age"
  | "dob"
  | "gender"
  | "blood_type"
  | "chronic_conditions"
  | "daily_medications"
  | "allergies"
  | "emergency_contact_name"
  | "emergency_contact_phone"
>;

/**
 * Năm mục điều dưỡng dựa vào khi thẩm định. Danh sách `null` nghĩa là chưa
 * khai báo; danh sách rỗng là đã khai "không có", nên vẫn tính là đủ.
 */
export function profileCompleteness(profile: CompletenessSource | null | undefined): ProfileCompleteness {
  const p = profile;
  const items: CompletenessItem[] = [
    { key: "basic", label: "Tuổi và giới tính", done: Boolean(p && (p.age != null || p.dob) && p.gender) },
    { key: "blood", label: "Nhóm máu", done: Boolean(p?.blood_type) },
    {
      key: "history",
      label: "Bệnh nền và thuốc đang dùng",
      done: Boolean(p && p.chronic_conditions != null && p.daily_medications != null),
    },
    { key: "allergy", label: "Dị ứng", done: Boolean(p && p.allergies != null) },
    {
      key: "contact",
      label: "Người liên hệ khẩn cấp",
      done: Boolean(p?.emergency_contact_name && p.emergency_contact_phone),
    },
  ];
  const done = items.filter((item) => item.done).length;
  return {
    items,
    done,
    total: items.length,
    percent: Math.round((done / items.length) * 100),
    missing: items.filter((item) => !item.done),
  };
}

/** Hồ sơ đủ thông tin nền để điều dưỡng đánh giá: tối thiểu ba trên năm mục. */
export const PROFILE_READY_MIN_ITEMS = 3;

// --- Hành trình của màn "Hôm nay" -----------------------------------------

function timeOf(iso: string | null | undefined): number {
  if (!iso) return Number.NaN;
  // Máy chủ trả giờ UTC không kèm "Z"; thiếu hậu tố thì đọc là UTC.
  const normalized = /[zZ]|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`;
  return Date.parse(normalized);
}

/** Phiên gần nhất theo hoạt động cuối, chỉ trong hồ sơ đang xem nếu có. */
export function latestSession(sessions: readonly Session[], profileId?: string | null): Session | null {
  const pool = profileId ? sessions.filter((s) => s.profile_id === profileId) : sessions;
  let best: Session | null = null;
  let bestTime = Number.NEGATIVE_INFINITY;
  for (const session of pool) {
    const t = timeOf(session.last_activity_at ?? session.started_at);
    const value = Number.isNaN(t) ? Number.NEGATIVE_INFINITY : t;
    if (best === null || value > bestTime) {
      best = session;
      bestTime = value;
    }
  }
  return best;
}

/** Kết quả đã chốt trong khoảng này vẫn được coi là hành trình hiện tại. */
export const RESULT_FRESH_HOURS = 24;

export type HomeFocus = "PROFILE" | "START_CHAT" | "CONTINUE_CHAT" | "AWAIT_NURSE" | "VIEW_RESULT";

export interface HomeJourney {
  stage: JourneyStage;
  complete: boolean;
  focus: HomeFocus;
  /** Phiên mà hành trình hiện tại đang bám theo, nếu có. */
  session: Session | null;
}

/**
 * Hành trình hiện tại trên màn "Hôm nay":
 * - đang có phiên dở thì quay lại trò chuyện;
 * - phiên vừa xong mà chưa có quyết định thì đang ở trạm thẩm định;
 * - kết quả chốt trong 24 giờ qua thì đang ở trạm cuối;
 * - còn lại là một hành trình mới: hồ sơ chưa đủ thì bắt đầu từ khai báo.
 */
export function homeJourney(
  session: Session | null,
  completeness: Pick<ProfileCompleteness, "done">,
  nowMs: number,
): HomeJourney {
  if (session) {
    const kind = sessionStatusKind(session);
    if (kind === "IN_PROGRESS") return { stage: 2, complete: false, focus: "CONTINUE_CHAT", session };
    if (kind === "AWAITING_NURSE") return { stage: 3, complete: false, focus: "AWAIT_NURSE", session };
    if (kind === "CONFIRMED" || kind === "ADJUSTED") {
      const decidedAt = timeOf(session.reviewed_at ?? session.completed_at ?? session.last_activity_at);
      const fresh = !Number.isNaN(decidedAt) && nowMs - decidedAt <= RESULT_FRESH_HOURS * 3_600_000;
      if (fresh) return { stage: 4, complete: true, focus: "VIEW_RESULT", session };
    }
  }
  const ready = completeness.done >= PROFILE_READY_MIN_ITEMS;
  return { stage: ready ? 2 : 1, complete: false, focus: ready ? "START_CHAT" : "PROFILE", session: null };
}

/** Chữ ngắn mô tả trạng thái thẩm định của một phiên đã xong. */
export function reviewDetail(session: Pick<Session, "review_status" | "reviewer_name">): string {
  if (session.review_status === "ASSIGNED") return "Điều dưỡng đã nhận ca và đang xem";
  if (session.review_status === "HANDED_OFF") {
    return session.reviewer_name ? `${session.reviewer_name} đã chốt mức` : "Điều dưỡng đã chốt mức";
  }
  return "Đang chờ điều dưỡng nhận ca";
}
