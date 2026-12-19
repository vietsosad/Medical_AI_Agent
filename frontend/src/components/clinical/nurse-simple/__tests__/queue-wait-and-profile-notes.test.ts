import { describe, expect, it } from "vitest";

import { hasProfileNotes } from "@/components/clinical/nurse-simple/case/ProfileNotesStrip";
import { waitBarShare } from "@/components/clinical/nurse-simple/queue/WaitBar";

describe("thanh chờ trên bảng ca và dải lưu ý của màn thẩm định", () => {
  it("thanh chờ đầy ở 90 phút, không âm, không tràn", () => {
    expect(waitBarShare(0)).toBe(0);
    expect(waitBarShare(45)).toBe(0.5);
    expect(waitBarShare(400)).toBe(1);
    expect(waitBarShare(-5)).toBe(0);
  });

  it("dải lưu ý chỉ hiện khi hồ sơ có dị ứng hoặc bệnh nền", () => {
    const profile = {
      full_name: "Bà Lan",
      relationship_type: "PARENT",
      is_primary: false,
      age: 72,
      gender: "FEMALE",
      phone_number: null,
      blood_type: "O+",
      chronic_conditions: [],
      allergies: [],
      emergency_contact_name: null,
      emergency_contact_phone: null,
    };
    expect(hasProfileNotes(null)).toBe(false);
    expect(hasProfileNotes(profile)).toBe(false);
    expect(hasProfileNotes({ ...profile, allergies: ["Penicillin"] })).toBe(true);
    expect(hasProfileNotes({ ...profile, chronic_conditions: ["Tăng huyết áp"] })).toBe(true);
    expect(hasProfileNotes({ ...profile, daily_medications: ["Thuốc A"] })).toBe(true);
  });
});
