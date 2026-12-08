"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { ChevronRight, IdCard } from "lucide-react";
import { motion } from "framer-motion";

import type { ProfileCompleteness } from "@/lib/care-journey";
import { DURATION, EASE_OUT } from "@/lib/motion";
import { cn } from "@/lib/utils";
import type { ProfileResponseDTO } from "@/services/profile.service";

const RING_RADIUS = 34;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;

function MissingChip() {
  return (
    <span className="inline-flex rounded-full bg-amber-100 px-2 text-sm font-semibold leading-6 text-amber-900 dark:bg-amber-950/60 dark:text-amber-100">
      Chưa khai báo
    </span>
  );
}

function listValue(values: string[] | null): ReactNode {
  if (values === null) return <MissingChip />;
  if (values.length === 0) return "Không có";
  return values.join(", ");
}

function maskPhone(phone: string): string {
  const digits = phone.replace(/\s+/g, "");
  return digits.length > 6 ? `${digits.slice(0, 4)} *** ${digits.slice(-3)}` : digits;
}

interface HealthProfileCardProps {
  profile: ProfileResponseDTO | null;
  completeness: ProfileCompleteness;
  className?: string;
}

/**
 * "Thẻ sức khỏe" thu gọn của hồ sơ đang xem: vòng hoàn thiện và năm mục điều
 * dưỡng dựa vào khi thẩm định. Mục chưa khai báo hiện rõ là chưa khai báo,
 * không bỏ trống, và nút duy nhất của thẻ dẫn thẳng tới mục còn thiếu.
 */
export function HealthProfileCard({ profile, completeness, className }: HealthProfileCardProps) {
  if (!profile) {
    return (
      <section aria-labelledby="health-card-title" className={cn("flex flex-col gap-4 rounded-3xl border border-border bg-card p-6", className)}>
        <h2 id="health-card-title" className="text-lg font-bold text-foreground">Hồ sơ sức khỏe</h2>
        <p className="text-base leading-7 text-muted-foreground">Bạn chưa có hồ sơ. Tạo hồ sơ để điều dưỡng biết rõ bệnh nền, thuốc và dị ứng của bạn.</p>
        <Link href="/profile" className="mt-auto inline-flex min-h-11 items-center gap-2 text-base font-semibold text-brand hover:text-brand-strong">
          Tạo hồ sơ
          <ChevronRight className="size-4" aria-hidden="true" />
        </Link>
      </section>
    );
  }

  const offset = RING_LENGTH * (1 - completeness.percent / 100);
  const firstMissing = completeness.missing[0];
  const allergies = profile.allergies;

  return (
    <section aria-labelledby="health-card-title" className={cn("flex flex-col gap-6 rounded-3xl border border-border bg-card p-6", className)}>
      <div className="flex items-center gap-4">
        <svg width="84" height="84" viewBox="0 0 84 84" role="img" aria-label={`Hồ sơ hoàn thiện ${completeness.done} trên ${completeness.total} mục`} className="shrink-0">
          <circle cx="42" cy="42" r={RING_RADIUS} fill="none" stroke="var(--muted)" strokeWidth="8" />
          <motion.circle
            cx="42"
            cy="42"
            r={RING_RADIUS}
            fill="none"
            stroke="var(--brand)"
            strokeWidth="8"
            strokeLinecap="round"
            strokeDasharray={RING_LENGTH}
            initial={{ strokeDashoffset: RING_LENGTH }}
            animate={{ strokeDashoffset: offset }}
            transition={{ duration: DURATION.slow * 2, ease: EASE_OUT, delay: 0.3 }}
            transform="rotate(-90 42 42)"
          />
          <text x="42" y="47" textAnchor="middle" className="fill-foreground text-base font-bold">
            {completeness.done}/{completeness.total}
          </text>
        </svg>
        <div className="flex flex-col gap-1">
          <h2 id="health-card-title" className="text-lg font-bold text-foreground">Hồ sơ sức khỏe</h2>
          <p className="text-sm leading-6 text-muted-foreground">
            {completeness.missing.length === 0
              ? "Đủ năm mục điều dưỡng cần khi thẩm định."
              : `Còn thiếu ${completeness.missing.length} mục. Điều dưỡng xem hồ sơ này khi thẩm định.`}
          </p>
        </div>
      </div>

      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm leading-6">
        <dt className="text-muted-foreground">Nhóm máu</dt>
        <dd className="font-semibold text-foreground">
          {profile.blood_type === null ? <MissingChip /> : profile.blood_type === "UNKNOWN" ? "Không rõ" : profile.blood_type}
        </dd>
        <dt className="text-muted-foreground">Bệnh nền</dt>
        <dd className="font-semibold text-foreground">{listValue(profile.chronic_conditions)}</dd>
        <dt className="text-muted-foreground">Thuốc đang dùng</dt>
        <dd className="font-semibold text-foreground">{listValue(profile.daily_medications)}</dd>
        <dt className="text-muted-foreground">Dị ứng</dt>
        <dd className="font-semibold text-foreground">
          {allergies && allergies.length > 0 ? (
            <span className="flex flex-wrap gap-1">
              {allergies.map((allergy) => (
                <span
                  key={allergy}
                  className="inline-flex rounded-full bg-rose-100 px-2 text-sm font-semibold leading-6 text-rose-900 dark:bg-rose-950/60 dark:text-rose-100"
                >
                  {allergy}
                </span>
              ))}
            </span>
          ) : (
            listValue(allergies)
          )}
        </dd>
        <dt className="text-muted-foreground">Liên hệ khẩn cấp</dt>
        <dd className="font-semibold text-foreground">
          {profile.emergency_contact_name && profile.emergency_contact_phone ? (
            `${profile.emergency_contact_name} · ${maskPhone(profile.emergency_contact_phone)}`
          ) : (
            <MissingChip />
          )}
        </dd>
      </dl>

      <div className="mt-auto flex flex-wrap items-center justify-between gap-x-4">
        <Link
          href="/profile/ehr"
          className="inline-flex min-h-11 items-center gap-2 text-base font-semibold text-brand transition-colors hover:text-brand-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
        >
          {firstMissing ? `Bổ sung ${firstMissing.label.toLowerCase()}` : "Xem và sửa hồ sơ"}
          <ChevronRight className="size-4" aria-hidden="true" />
        </Link>
        {/* Cùng dữ liệu, dạng đưa cho nhân viên cấp cứu đọc. */}
        <Link
          href="/profile/medical-id"
          className="inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
        >
          <IdCard className="size-4 text-rose-600 dark:text-rose-400" aria-hidden="true" />
          Thẻ y tế khẩn cấp
        </Link>
      </div>
    </section>
  );
}
