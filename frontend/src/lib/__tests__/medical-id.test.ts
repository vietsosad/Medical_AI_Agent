import { describe, expect, it } from "vitest";

import { ageFrom, buildMedicalId, dialable } from "@/lib/medical-id";
import type { ProfileResponseDTO } from "@/services/profile.service";
import type { EhrLiteDTO, EmergencyContactDTO } from "@/types/clinical-profile";

const TODAY = new Date(2026, 11, 7);

function profile(overrides: Partial<ProfileResponseDTO> = {}): ProfileResponseDTO {
  return {
    id: "p1",
    user_id: "u1",
    full_name: "Nguyễn Văn An",
    relationship_type: "SELF",
    is_primary: true,
    dob: "1968-03-01",
    avatar_color: "emerald",
    age: null,
    gender: "MALE",
    blood_type: "O+",
    height_cm: 168,
    weight_kg: 70,
    chronic_conditions: ["Tăng huyết áp"],
    daily_medications: ["Amlodipin"],
    allergies: ["Penicillin"],
    phone_number: null,
    emergency_contact_name: "Trần Thị Bình",
    emergency_contact_phone: "0912 345 678",
    updated_at: "2026-12-02T08:00:00",
    ...overrides,
  };
}

const ehr: EhrLiteDTO = {
  age: 58,
  gender: "MALE",
  blood_type: "O+",
  chronic_conditions: ["Tăng huyết áp", "Đái tháo đường type 2"],
  allergies: [
    { id: "a1", name: "Penicillin", type: "MEDICATION", severity: "HIGH" },
    { id: "a2", name: "Hải sản", type: "FOOD", severity: "LOW" },
  ],
  current_medications: [{ id: "m1", name: "Amlodipin", dosage: "5mg", frequency: "Hằng ngày" }],
  last_updated: "2026-12-02T08:00:00",
};

const contacts: EmergencyContactDTO[] = [
  { id: "c2", full_name: "Nguyễn Văn Bảo", relationship: "CHILD", phone_number: "0987 000 111", is_primary: false },
  { id: "c1", full_name: "Trần Thị Bình", relationship: "SPOUSE", phone_number: "+84 912-345-678", is_primary: true },
];

describe("buildMedicalId", () => {
  it("prefers the structured EHR (severity, dosage) and lists the primary contact first", () => {
    const view = buildMedicalId(profile(), ehr, contacts, TODAY);
    expect(view.identityLine).toBe("Nam · 58 tuổi · 01/03/1968");
    expect(view.allergies).toEqual([
      { key: "a1", name: "Penicillin", severe: true },
      { key: "a2", name: "Hải sản", severe: false },
    ]);
    expect(view.medications).toEqual(["Amlodipin 5mg"]);
    expect(view.conditions).toEqual(["Tăng huyết áp", "Đái tháo đường type 2"]);
    expect(view.contacts.map((contact) => contact.name)).toEqual(["Trần Thị Bình", "Nguyễn Văn Bảo"]);
    expect(view.contacts[0].dial).toBe("+84912345678");
    expect(view.missing).toEqual([]);
  });

  it("falls back to the profile when the EHR or contact list did not load", () => {
    const view = buildMedicalId(profile(), undefined, undefined, TODAY);
    expect(view.allergies.map((allergy) => allergy.name)).toEqual(["Penicillin"]);
    expect(view.medications).toEqual(["Amlodipin"]);
    expect(view.contacts).toEqual([
      expect.objectContaining({ name: "Trần Thị Bình", relation: "Người liên hệ khẩn cấp", primary: true }),
    ]);
  });

  it("names what is still missing, most urgent first, and never invents a blood type", () => {
    const view = buildMedicalId(
      profile({
        blood_type: "UNKNOWN",
        allergies: [],
        chronic_conditions: null,
        daily_medications: [],
        emergency_contact_name: null,
        emergency_contact_phone: null,
      }),
      undefined,
      [],
      TODAY,
    );
    expect(view.bloodType).toBeNull();
    expect(view.missing).toEqual(["người liên hệ khẩn cấp", "dị ứng", "nhóm máu", "bệnh nền", "thuốc đang dùng"]);
  });

  it("labels a family member's card with how they are related", () => {
    const view = buildMedicalId(profile({ is_primary: false, relationship_type: "CHILD", dob: null, age: 4 }), undefined, [], TODAY);
    expect(view.identityLine).toBe("Nam · 4 tuổi · Con");
  });
});

describe("helpers", () => {
  it("counts age in whole years, the day before a birthday included", () => {
    expect(ageFrom(new Date(1968, 2, 1), new Date(2026, 1, 28))).toBe(57);
    expect(ageFrom(new Date(1968, 2, 1), new Date(2026, 2, 1))).toBe(58);
  });

  it("keeps only what a dialler understands", () => {
    expect(dialable("(+84) 912.345 678")).toBe("+84912345678");
  });
});
