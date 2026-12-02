import { describe, expect, it } from "vitest";

import { countActions, nextCaseOf } from "@/components/clinical/nurse-simple/dashboard/NextActionPanel";
import type { SimpleNurseQueueItemDTO } from "@/types/simple-nurse";

function item(id: string, fields: Partial<SimpleNurseQueueItemDTO> = {}): SimpleNurseQueueItemDTO {
  return {
    session_id: id,
    initial_message: "Đau ngực",
    final_action: "RETURN_MATCH",
    ai_proposed_esi: 3,
    is_insufficient: false,
    session_status: "COMPLETED",
    attention_required: false,
    attention_reason: null,
    attention_raised_at: null,
    turn_count: 4,
    waiting_since: id,
    review_status: "WAITING_REVIEW",
    assigned_nurse_id: null,
    case_version: 1,
    unread_count: 0,
    patient_email: null,
    patient_name: null,
    final_esi: null,
    decision_type: null,
    decision_note: null,
    decided_at: null,
    parked_at: null,
    parked_by_nurse_id: null,
    parked_reason: null,
    ...fields,
  };
}

/** Thời gian chờ giả: `waiting_since` chính là id, tra bảng phút. */
const MINUTES: Record<string, number> = { a: 75, b: 40, c: 5, d: 31 };
const minutesOf = (iso: string) => MINUTES[iso] ?? 0;

describe("Cần làm ngay", () => {
  it("ca nên nhận tiếp là ca CHƯA AI NHẬN đứng đầu, giữ thứ tự máy chủ đã sắp", () => {
    const items = [item("a", { assigned_nurse_id: "nurse-2" }), item("b"), item("c")];
    expect(nextCaseOf(items)?.session_id).toBe("b");
    expect(nextCaseOf([item("a", { assigned_nurse_id: "me" })])).toBeNull();
    expect(nextCaseOf([])).toBeNull();
  });

  it("đếm ca cờ khẩn chưa ai nhận, ca chờ quá mốc cảnh báo và ca của tôi", () => {
    const items = [
      item("a", { attention_required: true }),
      item("b", { attention_required: true, assigned_nurse_id: "me" }),
      item("c", { assigned_nurse_id: "me" }),
      item("d"),
    ];
    const counts = countActions(items, "me", minutesOf);

    expect(counts.flaggedFree).toBe(1);
    expect(counts.flaggedLongest).toBe(75);
    // 75, 40 và 31 phút đều từ mốc 30 trở lên; ca 5 phút thì không.
    expect(counts.longWait).toBe(3);
    expect(counts.longestWait).toBe(75);
    expect(counts.mine).toBe(2);
  });

  it("hàng chờ trống hay chưa biết người xem thì không bịa số", () => {
    expect(countActions([], "me", minutesOf)).toEqual({
      flaggedFree: 0,
      flaggedLongest: null,
      longWait: 0,
      longestWait: null,
      mine: 0,
    });
    expect(countActions([item("c")], undefined, minutesOf).mine).toBe(0);
  });
});
