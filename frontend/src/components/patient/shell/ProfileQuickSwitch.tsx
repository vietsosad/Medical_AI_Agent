"use client";

import Link from "next/link";
import { Check, ChevronsUpDown, Plus } from "lucide-react";

import { avatarInitial, avatarToneClass, relationTitle } from "@/components/patient/family-identity";
import { isOwnProfile } from "@/components/patient/history-model";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { profileCompleteness } from "@/lib/care-journey";
import { cn } from "@/lib/utils";

import { useActiveProfile } from "./use-active-profile";

/**
 * Ô "đang xem hồ sơ của ai" trên thanh bên. Bấm để đổi sang hồ sơ người thân;
 * mọi màn phía người bệnh đọc cùng lựa chọn này qua useActiveProfile.
 */
export function ProfileQuickSwitch() {
  const { profiles, active, isLoading, setActive } = useActiveProfile();

  if (isLoading) {
    return <div aria-busy="true" aria-label="Đang tải hồ sơ" className="skeleton-sweep relative h-16 overflow-hidden rounded-2xl bg-muted" />;
  }

  if (!active) {
    return (
      <Link
        href="/profile"
        className="flex min-h-14 items-center gap-4 rounded-2xl border border-dashed border-border px-4 text-sm font-semibold text-brand-ink transition-colors hover:bg-brand-soft"
      >
        <Plus className="size-5" aria-hidden="true" />
        Tạo hồ sơ sức khỏe
      </Link>
    );
  }

  return (
    <Dialog>
      <DialogTrigger asChild>
        <button
          type="button"
          className="flex min-h-14 w-full items-center gap-4 rounded-2xl border border-border bg-background px-4 py-2 text-left transition-colors hover:border-brand-edge hover:bg-brand-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
          aria-label={`Đang xem hồ sơ của ${active.full_name}. Đổi hồ sơ`}
        >
          <span
            className={cn(
              "flex size-10 shrink-0 items-center justify-center rounded-full text-sm font-bold",
              avatarToneClass(active.avatar_color),
            )}
            aria-hidden="true"
          >
            {avatarInitial(active.full_name)}
          </span>
          <span className="flex min-w-0 flex-1 flex-col">
            <span className="truncate text-sm font-semibold text-foreground">{active.full_name}</span>
            <span className="truncate text-sm text-muted-foreground">
              {isOwnProfile(active) ? "Hồ sơ của bạn" : relationTitle(active)}
            </span>
          </span>
          <ChevronsUpDown className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        </button>
      </DialogTrigger>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Đang xem hồ sơ của ai?</DialogTitle>
          <DialogDescription>
            Trò chuyện, thẻ sức khỏe và lịch sử trên các màn sẽ theo hồ sơ bạn chọn.
          </DialogDescription>
        </DialogHeader>
        <ul className="flex flex-col gap-2">
          {profiles.map((profile) => {
            const selected = profile.id === active.id;
            const completeness = profileCompleteness(profile);
            return (
              <li key={profile.id}>
                <button
                  type="button"
                  onClick={() => setActive(profile.id)}
                  aria-pressed={selected}
                  className={cn(
                    "flex min-h-14 w-full items-center gap-4 rounded-2xl border px-4 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                    selected ? "border-brand bg-brand-soft" : "border-border hover:bg-muted",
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
                    <span className="truncate text-base font-semibold text-foreground">{profile.full_name}</span>
                    <span className="text-sm text-muted-foreground">
                      {isOwnProfile(profile) ? "Bạn" : relationTitle(profile)} · hồ sơ {completeness.done}/
                      {completeness.total} mục
                    </span>
                  </span>
                  {selected && <Check className="size-5 shrink-0 text-brand" aria-hidden="true" />}
                </button>
              </li>
            );
          })}
        </ul>
        <Link
          href="/profile"
          className="flex min-h-12 items-center justify-center gap-2 rounded-2xl border border-dashed border-border text-sm font-semibold text-brand-ink transition-colors hover:bg-brand-soft"
        >
          <Plus className="size-4" aria-hidden="true" />
          Quản lý hồ sơ gia đình
        </Link>
      </DialogContent>
    </Dialog>
  );
}
