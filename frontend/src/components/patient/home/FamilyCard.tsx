"use client";

import Link from "next/link";
import { Plus } from "lucide-react";

import { avatarInitial, avatarToneClass, relationTitle } from "@/components/patient/family-identity";
import { isOwnProfile } from "@/components/patient/history-model";
import { profileCompleteness } from "@/lib/care-journey";
import { cn } from "@/lib/utils";
import type { ProfileResponseDTO } from "@/services/profile.service";

const MAX_VISIBLE = 4;

interface FamilyCardProps {
  profiles: ProfileResponseDTO[];
  activeId: string | null;
  onSelect: (profileId: string) => void;
  className?: string;
}

/** Hồ sơ trong gia đình; bấm một hồ sơ để cả màn chuyển sang người đó. */
export function FamilyCard({ profiles, activeId, onSelect, className }: FamilyCardProps) {
  const visible = profiles.slice(0, MAX_VISIBLE);
  return (
    <section aria-labelledby="family-card-title" className={cn("flex flex-col gap-4 rounded-3xl border border-border bg-card p-6", className)}>
      <h2 id="family-card-title" className="text-lg font-bold text-foreground">Gia đình</h2>
      {visible.length > 0 ? (
        <ul className="flex flex-col gap-2">
          {visible.map((profile) => {
            const selected = profile.id === activeId;
            const completeness = profileCompleteness(profile);
            return (
              <li key={profile.id}>
                <button
                  type="button"
                  onClick={() => onSelect(profile.id)}
                  aria-pressed={selected}
                  className={cn(
                    "flex min-h-14 w-full items-center gap-4 rounded-2xl border px-4 py-2 text-left transition-colors duration-[180ms] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                    selected ? "border-brand-edge bg-brand-soft" : "border-border hover:bg-muted",
                  )}
                >
                  <span
                    className={cn(
                      "flex size-10 shrink-0 items-center justify-center rounded-full text-sm font-bold",
                      avatarToneClass(profile.avatar_color),
                    )}
                    aria-hidden="true"
                  >
                    {avatarInitial(profile.full_name)}
                  </span>
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate text-base font-semibold text-foreground">
                      {isOwnProfile(profile) ? "Bạn" : relationTitle(profile)} · {profile.full_name}
                    </span>
                    <span className="text-sm text-muted-foreground">
                      Hồ sơ {completeness.done}/{completeness.total} mục{selected ? " · đang xem" : ""}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-base leading-7 text-muted-foreground">Chưa có hồ sơ nào trong gia đình.</p>
      )}
      <Link
        href="/profile"
        className="mt-auto inline-flex min-h-12 items-center justify-center gap-2 rounded-2xl border border-dashed border-border text-base font-semibold text-brand-ink transition-colors duration-[180ms] hover:bg-brand-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
      >
        <Plus className="size-5" aria-hidden="true" />
        Khai báo cho người thân
      </Link>
    </section>
  );
}
