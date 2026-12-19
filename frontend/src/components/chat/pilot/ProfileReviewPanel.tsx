"use client";

import { useEffect, useRef } from "react";
import { ExternalLink } from "lucide-react";

import { genderLabel, relationLabel } from "@/lib/profile-labels";
import type { ProfileReview } from "@/schemas/simple-triage.schema";
import type { ProfileChoice } from "@/types/simple-triage";

export function EditHealthProfile({ profileId }: { profileId: string }) {
  return (
    <a
      href={`/profile/ehr?for=${encodeURIComponent(profileId)}`}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex min-h-11 items-center gap-2 rounded-lg text-sm font-semibold text-brand underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-brand"
    >
      Cập nhật hồ sơ
      <ExternalLink aria-hidden="true" className="size-4" />
      <span className="sr-only">trong thẻ mới</span>
    </a>
  );
}

export function ProfileReviewPanel({
  profileId, review, onChoose,
}: {
  profileId: string;
  review: ProfileReview;
  onChoose: (choice: ProfileChoice) => void;
}) {
  const region = useRef<HTMLElement>(null);
  useEffect(() => {
    region.current?.focus();
  }, [review.revision]);

  const { context, name, revision, changed } = review;
  const demographics = [
    relationLabel(review.relationship),
    context.age !== null && `${context.age} tuổi`,
    genderLabel(context.gender),
    context.height_cm && `${context.height_cm} cm`,
    context.weight_kg && `${context.weight_kg} kg`,
    context.bmi !== null && `BMI ${context.bmi}`,
    context.blood_type && `Nhóm máu ${context.blood_type}`,
  ].filter(Boolean).join(" · ");
  const groups = [
    ["Bệnh nền", context.chronic_conditions],
    ["Dị ứng", context.allergies],
    ["Thuốc đang dùng", context.daily_medications],
  ] as const;

  return (
    <section
      ref={region}
      tabIndex={-1}
      aria-labelledby="review-heading"
      className="space-y-4 rounded-2xl border border-brand/30 bg-card p-4 text-base leading-6 text-foreground wrap-anywhere focus-visible:outline-2 focus-visible:outline-brand sm:p-6"
    >
      <header>
        <h2 id="review-heading" className="text-lg font-bold">
          {changed ? "Hồ sơ vừa thay đổi" : "Kiểm tra hồ sơ trước khi gửi"}
        </h2>
        <p className="mt-2 font-semibold">{name}</p>
        {demographics && <p className="text-sm text-muted-foreground">{demographics}</p>}
      </header>
      <dl className="divide-y divide-border border-y border-border text-sm">
        {groups.map(([title, values]) => (
          <div key={title} className="grid gap-x-4 py-2 sm:grid-cols-[9rem_1fr]">
            <dt className="font-semibold">{title}</dt>
            <dd>{values.join(", ") || "Chưa khai báo"}</dd>
          </div>
        ))}
      </dl>
      <p>
        Tin nhắn đang chờ bạn chọn. Trợ lý có thể dùng hồ sơ để hỏi thêm trong phiên này.
        Nếu bỏ qua, nhân viên y tế vẫn có thể xem hồ sơ gắn với ca.
      </p>
      <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center sm:gap-4">
        <button
          type="button"
          className="min-h-11 rounded-xl bg-brand px-4 font-semibold text-brand-foreground hover:bg-brand-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
          onClick={() => onChoose({ revision, action: "CONFIRM" })}
        >
          Dùng hồ sơ và gửi
        </button>
        <button
          type="button"
          className="min-h-11 rounded-xl border border-border px-4 font-semibold hover:bg-muted focus-visible:outline-2 focus-visible:outline-brand"
          onClick={() => onChoose({ revision, action: "SKIP" })}
        >
          Bỏ qua và gửi
        </button>
        <EditHealthProfile profileId={profileId} />
      </div>
    </section>
  );
}
