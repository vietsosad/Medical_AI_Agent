import { describe, expect, it } from "vitest";

import {
  carePlanFor,
  caseCodeOf,
  followUpDay,
  followUpLabel,
  followUpPromptSession,
  followUpStrip,
  RETURN_NOW_SIGNS,
} from "@/lib/care-plan";

const HOUR = 60 * 60 * 1000;
const NOW = Date.parse("2026-12-07T10:00:00Z");

describe("carePlanFor", () => {
  it("turns ESI 1-2 into an emergency plan where documents never delay leaving", () => {
    for (const esi of [1, 2] as const) {
      const plan = carePlanFor(esi, "session-abcd1234");
      expect(plan.checklistTitle).toBe("Nếu kịp, mang theo");
      expect(plan.goDetail.toLowerCase()).toContain("không tự lái xe");
      expect(plan.returnTitle).toBe("Trên đường đi, gọi 115 ngay nếu");
      expect(plan.pointsToFacilities).toBe(true);
    }
  });

  it("only points to nearby facilities while the level still means going somewhere soon", () => {
    expect(carePlanFor(3, "s").pointsToFacilities).toBe(true);
    expect(carePlanFor(4, "s").pointsToFacilities).toBe(false);
    expect(carePlanFor(5, "s").pointsToFacilities).toBe(false);
  });

  it("reminds the patient of the medicines on their own profile, and of the case code", () => {
    const plan = carePlanFor(3, "0b9c-4f5e-aa11-ffee1234", ["Amlodipin 5mg", " ", "Metformin 500mg"]);
    expect(plan.checklist.find((item) => item.key === "medications")?.detail).toBe("Amlodipin 5mg · Metformin 500mg");
    expect(plan.caseCode).toBe("FFEE1234");
    expect(plan.deskScript).toContain("mức ưu tiên 3");
  });

  it("caps a long medicine list instead of flooding the checklist", () => {
    const plan = carePlanFor(4, "s", ["A", "B", "C", "D", "E", "F"]);
    expect(plan.checklist.find((item) => item.key === "medications")?.detail).toBe("A · B · C · D và 2 thuốc khác");
  });

  it("never diagnoses or prescribes in any plan", () => {
    const words = [1, 2, 3, 4, 5]
      .map((esi) => carePlanFor(esi as 1, "s"))
      .flatMap((plan) => [plan.goTitle, plan.goDetail, plan.deskScript, ...plan.checklist.map((item) => item.label)])
      .concat(RETURN_NOW_SIGNS.map((sign) => sign.text))
      .join(" ")
      .toLowerCase();
    for (const banned of ["chẩn đoán", "bạn bị", "uống thuốc", "liều", "kê đơn"]) {
      expect(words).not.toContain(banned);
    }
  });

  it("reads the case code the way the detail header prints it", () => {
    expect(caseCodeOf("8f3e2a1b-0000-4000-8000-00001a2b3c4d")).toBe("1A2B3C4D");
  });
});

describe("follow-up prompt", () => {
  const base = {
    session_id: "a",
    reviewed_at: "2026-12-05T08:00:00Z",
    follow_up_open: true,
    last_follow_up_at: null,
    follow_up_closes_at: "2026-12-19T08:00:00Z",
  };

  it("asks about the most recently decided case that is still open", () => {
    const older = { ...base, session_id: "older", reviewed_at: "2026-12-01T08:00:00Z" };
    const newer = { ...base, session_id: "newer", reviewed_at: "2026-12-06T08:00:00Z" };
    expect(followUpPromptSession([older, newer], NOW)?.session_id).toBe("newer");
  });

  it("stays quiet for a day after the last check-in and for closed windows", () => {
    const recent = { ...base, last_follow_up_at: new Date(NOW - 2 * HOUR).toISOString() };
    const closed = { ...base, session_id: "closed", follow_up_open: false };
    expect(followUpPromptSession([recent, closed], NOW)).toBeNull();
    const yesterday = { ...base, last_follow_up_at: new Date(NOW - 21 * HOUR).toISOString() };
    expect(followUpPromptSession([yesterday], NOW)?.session_id).toBe("a");
  });

  it("counts the day of the window from the nurse's decision", () => {
    expect(followUpDay(base, NOW)).toEqual({ day: 3, total: 14 });
    expect(followUpDay({ ...base, reviewed_at: null }, NOW)).toBeNull();
  });

  it("names where the patient went only when they sought care", () => {
    expect(followUpLabel("SOUGHT_CARE", "EMERGENCY")).toBe("Đã đi khám · Khoa cấp cứu");
    expect(followUpLabel("WORSE", null)).toBe("Nặng hơn");
  });
});

describe("followUpStrip", () => {
  const closesAt = new Date(Date.parse("2026-12-19T08:00:00Z"));
  const at = (iso: string) => ({ created_at: iso });

  it("lays the window out day by day and marks today", () => {
    const slots = followUpStrip([], closesAt, 14, Date.parse("2026-12-07T10:00:00Z"));
    expect(slots).toHaveLength(14);
    expect(slots.map((slot) => slot.day)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]);
    expect(slots.findIndex((slot) => slot.today)).toBe(2);
    expect(slots.every((slot) => slot.status === null)).toBe(true);
  });

  it("keeps the latest answer of a day but never drops a danger flag", () => {
    const slots = followUpStrip(
      [
        { status: "BETTER", flagged: false, ...at("2026-12-06T20:00:00Z") },
        { status: "WORSE", flagged: true, ...at("2026-12-06T09:00:00Z") },
        { status: "SOUGHT_CARE", flagged: false, ...at("2026-12-05T15:00:00Z") },
      ],
      closesAt,
      14,
      Date.parse("2026-12-07T10:00:00Z"),
    );
    expect(slots[0]).toMatchObject({ status: "SOUGHT_CARE", flagged: false });
    expect(slots[1]).toMatchObject({ status: "BETTER", flagged: true });
    expect(slots[2]).toMatchObject({ status: null, today: true });
  });

  it("puts an answer sent in the first minute of a new day on today's slot", () => {
    // Điều dưỡng chốt lúc 08:00:42; giao diện chỉ biết giờ tới đầu phút (08:00:00).
    const closesWithSeconds = new Date(Date.parse("2026-12-19T08:00:42Z"));
    const slots = followUpStrip(
      [{ status: "WORSE", flagged: false, ...at("2026-12-07T08:00:50Z") }],
      closesWithSeconds,
      14,
      Date.parse("2026-12-07T08:00:00Z"),
    );
    const today = slots.findIndex((slot) => slot.today);
    expect(today).toBe(2);
    expect(slots[today]).toMatchObject({ status: "WORSE" });
  });

  it("ignores answers outside the window and has no today once it has closed", () => {
    const slots = followUpStrip(
      [{ status: "SAME", flagged: false, ...at("2026-11-01T00:00:00Z") }],
      closesAt,
      14,
      Date.parse("2026-12-25T00:00:00Z"),
    );
    expect(slots.some((slot) => slot.status !== null)).toBe(false);
    expect(slots.some((slot) => slot.today)).toBe(false);
  });
});
