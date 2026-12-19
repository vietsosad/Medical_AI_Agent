"use client";

import { motion } from "framer-motion";
import { ClipboardList, Droplet, Pill, TriangleAlert } from "lucide-react";

import { riseIn } from "@/components/clinical/nurse-simple/case/case-motion";
import type { SimpleNursePatientContactDTO } from "@/types/simple-nurse";

type CaseProfile = NonNullable<SimpleNursePatientContactDTO["profile"]>;

export function hasProfileNotes(profile: CaseProfile | null): profile is CaseProfile {
  return Boolean(profile && (profile.allergies.length || profile.chronic_conditions.length || profile.daily_medications?.length));
}

/**
 * "Lưu ý từ hồ sơ": dị ứng và bệnh nền của người được khai, kéo lên ngay dưới
 * tiêu đề ca để điều dưỡng thấy TRƯỚC khi đọc tóm tắt và chốt mức. Panel liên
 * lạc vẫn giữ bản đầy đủ; dải này chỉ hiện khi hồ sơ có ít nhất một mục, để
 * không thêm một dòng trống cho ca không có gì cần lưu ý.
 */
export function ProfileNotesStrip({ profile, delay = 0.05 }: { profile: CaseProfile | null; delay?: number }) {
  if (!hasProfileNotes(profile)) return null;
  return (
    <motion.section
      {...riseIn(delay)}
      aria-label="Lưu ý từ hồ sơ sức khỏe"
      className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-2xl border border-border bg-card px-4 py-2"
    >
      <span className="text-sm font-bold text-foreground">Hồ sơ hiện tại · Cần đối chiếu</span>
      {profile.allergies.length > 0 && (
        <span className="flex flex-wrap items-center gap-2 text-sm">
          <span className="inline-flex items-center gap-1 font-semibold text-rose-800 dark:text-rose-200">
            <TriangleAlert className="size-4" aria-hidden="true" />
            Dị ứng:
          </span>
          {profile.allergies.map((allergy) => (
            <span
              key={allergy}
              className="rounded-full border border-rose-200 bg-rose-50 px-2 font-semibold leading-6 text-rose-900 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-100"
            >
              {allergy}
            </span>
          ))}
        </span>
      )}
      {profile.chronic_conditions.length > 0 && (
        <span className="flex flex-wrap items-center gap-2 text-sm text-foreground">
          <span className="inline-flex items-center gap-1 font-semibold">
            <ClipboardList className="size-4 text-muted-foreground" aria-hidden="true" />
            Bệnh nền:
          </span>
          {profile.chronic_conditions.join(", ")}
        </span>
      )}
      {profile.daily_medications && profile.daily_medications.length > 0 && (
        <span className="flex flex-wrap items-center gap-2 text-sm text-foreground wrap-anywhere">
          <span className="inline-flex items-center gap-1 font-semibold">
            <Pill className="size-4 text-muted-foreground" aria-hidden="true" />
            Thuốc đang dùng
          </span>
          {profile.daily_medications.join(", ")}
        </span>
      )}
      {profile.blood_type && (
        <span className="inline-flex items-center gap-1 text-sm text-foreground">
          <Droplet className="size-4 text-muted-foreground" aria-hidden="true" />
          Nhóm máu <span className="font-semibold">{profile.blood_type}</span>
        </span>
      )}
    </motion.section>
  );
}
