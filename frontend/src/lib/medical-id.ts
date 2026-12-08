/**
 * "Thẻ y tế khẩn cấp": gom thông tin nhân viên cấp cứu cần hỏi đầu tiên (dị
 * ứng, bệnh nền, thuốc đang dùng, nhóm máu, người thân) từ hồ sơ người bệnh tự
 * khai. Hàm thuần: không gọi API, không suy diễn điều gì ngoài dữ liệu đã có.
 */
import { genderLabel, relationLabel } from "@/lib/profile-labels";
import type { ProfileResponseDTO } from "@/services/profile.service";
import type { EhrLiteDTO, EmergencyContactDTO, RelationshipType } from "@/types/clinical-profile";

export interface MedicalIdContact {
  key: string;
  name: string;
  relation: string;
  phone: string;
  /** Số chỉ còn chữ số và dấu +, để gắn vào `tel:`. */
  dial: string;
  primary: boolean;
}

export interface MedicalIdAllergy {
  key: string;
  name: string;
  /** Mức nặng người bệnh tự khai: nặng thì in đậm hơn. */
  severe: boolean;
}

export interface MedicalIdView {
  name: string;
  /** "Nam · 58 tuổi · 01/03/1968": chỉ những phần có dữ liệu. */
  identityLine: string;
  bloodType: string | null;
  allergies: MedicalIdAllergy[];
  conditions: string[];
  medications: string[];
  heightCm: number | null;
  weightKg: number | null;
  contacts: MedicalIdContact[];
  updatedAt: Date | null;
  /** Mục còn trống, theo thứ tự quan trọng với nhân viên cấp cứu. */
  missing: string[];
}

const CONTACT_RELATION: Record<RelationshipType, string> = {
  SPOUSE: "Vợ hoặc chồng",
  PARENT: "Cha mẹ",
  CHILD: "Con",
  SIBLING: "Anh chị em",
  FRIEND: "Bạn bè",
  OTHER: "Người thân",
};

function parseDay(value: string | null | undefined): Date | null {
  if (!value) return null;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/** Tuổi tròn năm từ ngày sinh tại thời điểm `now`. */
export function ageFrom(dob: Date, now: Date): number {
  let age = now.getFullYear() - dob.getFullYear();
  const beforeBirthday =
    now.getMonth() < dob.getMonth() || (now.getMonth() === dob.getMonth() && now.getDate() < dob.getDate());
  if (beforeBirthday) age -= 1;
  return Math.max(0, age);
}

export function dialable(phone: string): string {
  return phone.replace(/[^\d+]/g, "");
}

function cleanList(values: readonly string[] | null | undefined): string[] {
  return (values ?? []).map((value) => value.trim()).filter(Boolean);
}

export function buildMedicalId(
  profile: ProfileResponseDTO,
  ehr: EhrLiteDTO | null | undefined,
  contacts: readonly EmergencyContactDTO[] | null | undefined,
  now: Date,
): MedicalIdView {
  const dob = parseDay(profile.dob);
  const age = dob ? ageFrom(dob, now) : (ehr?.age ?? profile.age);
  const identityLine = [
    genderLabel(ehr?.gender ?? profile.gender),
    age !== null && age !== undefined ? `${age} tuổi` : null,
    dob ? dob.toLocaleDateString("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" }) : null,
    profile.is_primary ? null : relationLabel(profile.relationship_type),
  ]
    .filter(Boolean)
    .join(" · ");

  const rawBlood = ehr?.blood_type ?? profile.blood_type;
  const bloodType = rawBlood && rawBlood !== "UNKNOWN" ? rawBlood : null;

  // EHR-lite giữ mức nặng của dị ứng và liều thuốc; hồ sơ chỉ còn tên. Ưu tiên
  // bản đầy đủ, rơi về tên khi EHR-lite chưa tải được.
  const allergies: MedicalIdAllergy[] = ehr?.allergies.length
    ? ehr.allergies
        .filter((item) => item.name.trim())
        .map((item) => ({ key: item.id, name: item.name.trim(), severe: item.severity === "HIGH" }))
    : cleanList(profile.allergies).map((name, index) => ({ key: `allergy-${index}-${name}`, name, severe: true }));

  const medications = ehr?.current_medications.length
    ? ehr.current_medications
        .filter((item) => item.name.trim())
        .map((item) => [item.name.trim(), item.dosage?.trim()].filter(Boolean).join(" "))
    : cleanList(profile.daily_medications);

  const conditions = cleanList(ehr?.chronic_conditions.length ? ehr.chronic_conditions : profile.chronic_conditions);

  const fromList: MedicalIdContact[] = (contacts ?? [])
    .filter((contact) => contact.full_name.trim() && contact.phone_number.trim())
    .map((contact, index) => ({
      key: contact.id ?? `contact-${index}-${contact.phone_number}`,
      name: contact.full_name.trim(),
      relation: CONTACT_RELATION[contact.relationship] ?? "Người thân",
      phone: contact.phone_number.trim(),
      dial: dialable(contact.phone_number),
      primary: contact.is_primary,
    }))
    .sort((a, b) => Number(b.primary) - Number(a.primary));
  const fallbackContact =
    !fromList.length && profile.emergency_contact_name && profile.emergency_contact_phone
      ? [
          {
            key: "primary-contact",
            name: profile.emergency_contact_name,
            relation: "Người liên hệ khẩn cấp",
            phone: profile.emergency_contact_phone,
            dial: dialable(profile.emergency_contact_phone),
            primary: true,
          },
        ]
      : [];
  const contactsView = fromList.length ? fromList : fallbackContact;

  const missing = [
    !contactsView.length ? "người liên hệ khẩn cấp" : null,
    !allergies.length ? "dị ứng" : null,
    !bloodType ? "nhóm máu" : null,
    !conditions.length ? "bệnh nền" : null,
    !medications.length ? "thuốc đang dùng" : null,
  ].filter((item): item is string => item !== null);

  return {
    name: profile.full_name,
    identityLine,
    bloodType,
    allergies,
    conditions,
    medications,
    heightCm: ehr?.height_cm ?? profile.height_cm,
    weightKg: ehr?.weight_kg ?? profile.weight_kg,
    contacts: contactsView,
    updatedAt: parseDay(ehr?.last_updated ?? profile.updated_at),
    missing,
  };
}
