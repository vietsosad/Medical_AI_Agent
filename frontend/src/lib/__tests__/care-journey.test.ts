import { describe, expect, it } from "vitest";

import {
  homeJourney,
  journeyProgress,
  journeyStations,
  latestSession,
  profileCompleteness,
  reviewDetail,
  stageOfSession,
} from "@/lib/care-journey";
import type { ProfileResponseDTO } from "@/services/profile.service";
import type { SimpleTriageSessionSummaryDTO } from "@/types/simple-triage";

const NOW = Date.parse("2026-12-01T03:00:00Z");

function session(overrides: Partial<SimpleTriageSessionSummaryDTO> = {}): SimpleTriageSessionSummaryDTO {
  return {
    session_id: "s-1",
    status: "COMPLETED",
    profile_id: "p-self",
    initial_message: "Tôi bị đau đầu",
    turn_count: 4,
    started_at: "2026-12-01T01:00:00",
    last_activity_at: "2026-12-01T01:10:00",
    completed_at: "2026-12-01T01:10:00",
    final_route: "TRIAGE",
    final_action: "RETURN_MATCH",
    matched_esi_levels: [3],
    final_message: null,
    final_concepts: [],
    review_status: "WAITING_REVIEW",
    is_overridden: false,
    final_esi: null,
    decision_type: null,
    decision_reason_code: null,
    decision_note: null,
    reviewer_name: null,
    reviewed_at: null,
    review_display_status: "PENDING_REVIEW",
    unread_from_staff: 0,
    ...overrides,
  } as SimpleTriageSessionSummaryDTO;
}

const FULL_PROFILE: Pick<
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
> = {
  age: 34,
  dob: null,
  gender: "FEMALE",
  blood_type: "O+",
  chronic_conditions: ["Tăng huyết áp"],
  daily_medications: [],
  allergies: [],
  emergency_contact_name: "Chị Lan",
  emergency_contact_phone: "0912345482",
};

describe("trạm của một phiên", () => {
  it("phiên đang hỏi và phiên đã dừng vẫn ở trạm trò chuyện", () => {
    expect(stageOfSession("IN_PROGRESS")).toBe(2);
    expect(stageOfSession("STOPPED")).toBe(2);
  });

  it("phiên chờ điều dưỡng ở trạm thẩm định, phiên đã chốt ở trạm cuối", () => {
    expect(stageOfSession("AWAITING_NURSE")).toBe(3);
    expect(stageOfSession("CONFIRMED")).toBe(4);
    expect(stageOfSession("ADJUSTED")).toBe(4);
  });

  it("tô kín các trạm trước, sáng trạm hiện tại, để trống các trạm sau", () => {
    expect(journeyStations(3).map((s) => s.state)).toEqual(["done", "done", "current", "upcoming"]);
    expect(journeyStations(4, {}, true).map((s) => s.state)).toEqual(["done", "done", "done", "done"]);
    expect(journeyProgress(1)).toBe(0);
    expect(journeyProgress(3)).toBeCloseTo(66.67, 1);
    expect(journeyProgress(4, true)).toBe(100);
  });
});

describe("độ đầy đủ của hồ sơ", () => {
  it("danh sách rỗng là đã khai 'không có', chỉ null mới là chưa khai", () => {
    expect(profileCompleteness(FULL_PROFILE).done).toBe(5);
    const missingAllergy = profileCompleteness({ ...FULL_PROFILE, allergies: null });
    expect(missingAllergy.done).toBe(4);
    expect(missingAllergy.percent).toBe(80);
    expect(missingAllergy.missing.map((m) => m.key)).toEqual(["allergy"]);
  });

  it("bệnh nền và thuốc phải cùng được khai mới tính mục đó", () => {
    expect(profileCompleteness({ ...FULL_PROFILE, daily_medications: null }).missing.map((m) => m.key)).toEqual([
      "history",
    ]);
  });

  it("không có hồ sơ thì không mục nào đủ", () => {
    expect(profileCompleteness(null).done).toBe(0);
  });
});

describe("hành trình trên màn Hôm nay", () => {
  it("phiên đang hỏi dở thì mời quay lại trò chuyện", () => {
    const j = homeJourney(session({ status: "ACTIVE", completed_at: null }), { done: 5 }, NOW);
    expect(j).toMatchObject({ stage: 2, focus: "CONTINUE_CHAT", complete: false });
  });

  it("phiên xong chưa có quyết định thì đang ở trạm thẩm định", () => {
    expect(homeJourney(session(), { done: 5 }, NOW)).toMatchObject({ stage: 3, focus: "AWAIT_NURSE" });
  });

  it("kết quả chốt trong 24 giờ qua là trạm cuối đã xong", () => {
    const decided = session({
      review_status: "HANDED_OFF",
      review_display_status: "APPROVED",
      final_esi: 3,
      reviewed_at: "2026-12-01T02:00:00",
    });
    expect(homeJourney(decided, { done: 5 }, NOW)).toMatchObject({ stage: 4, complete: true, focus: "VIEW_RESULT" });
  });

  it("kết quả đã cũ thì bắt đầu một hành trình mới", () => {
    const old = session({
      review_status: "HANDED_OFF",
      review_display_status: "APPROVED",
      final_esi: 4,
      reviewed_at: "2026-11-24T13:14:00",
    });
    expect(homeJourney(old, { done: 5 }, NOW)).toMatchObject({ stage: 2, focus: "START_CHAT", session: null });
  });

  it("hồ sơ chưa đủ ba mục thì bắt đầu từ khai báo", () => {
    expect(homeJourney(null, { done: 2 }, NOW)).toMatchObject({ stage: 1, focus: "PROFILE" });
    expect(homeJourney(null, { done: 3 }, NOW)).toMatchObject({ stage: 2, focus: "START_CHAT" });
  });
});

describe("phiên gần nhất", () => {
  it("chọn theo hoạt động cuối và chỉ trong hồ sơ đang xem", () => {
    const a = session({ session_id: "a", last_activity_at: "2026-11-30T10:00:00" });
    const b = session({ session_id: "b", last_activity_at: "2026-12-01T01:00:00", profile_id: "p-mom" });
    const c = session({ session_id: "c", last_activity_at: "2026-11-29T10:00:00" });
    expect(latestSession([a, b, c])?.session_id).toBe("b");
    expect(latestSession([a, b, c], "p-self")?.session_id).toBe("a");
    expect(latestSession([], "p-self")).toBeNull();
  });

  it("giờ UTC không kèm hậu tố vẫn so được với giờ có hậu tố", () => {
    const naive = session({ session_id: "naive", last_activity_at: "2026-12-01T02:00:00" });
    const zoned = session({ session_id: "zoned", last_activity_at: "2026-12-01T01:30:00Z" });
    expect(latestSession([zoned, naive])?.session_id).toBe("naive");
  });
});

describe("chữ mô tả trạng thái thẩm định", () => {
  it("phân biệt chờ nhận, đã nhận và đã chốt", () => {
    expect(reviewDetail({ review_status: "WAITING_REVIEW", reviewer_name: null })).toBe("Đang chờ điều dưỡng nhận ca");
    expect(reviewDetail({ review_status: "ASSIGNED", reviewer_name: null })).toBe("Điều dưỡng đã nhận ca và đang xem");
    expect(reviewDetail({ review_status: "HANDED_OFF", reviewer_name: "ĐD. Thu Lan" })).toBe("ĐD. Thu Lan đã chốt mức");
  });
});
