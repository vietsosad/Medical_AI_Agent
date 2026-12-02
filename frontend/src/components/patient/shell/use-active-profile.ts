"use client";

import { isOwnProfile } from "@/components/patient/history-model";
import { useGetProfiles } from "@/queries/useProfileQueries";
import type { ProfileResponseDTO } from "@/services/profile.service";
import { useActiveProfileStore } from "@/store/useActiveProfileStore";

export interface ActiveProfileView {
  profiles: ProfileResponseDTO[];
  /** Hồ sơ đang xem: hồ sơ đã chọn, nếu chưa chọn thì hồ sơ chính chủ. */
  active: ProfileResponseDTO | null;
  isLoading: boolean;
  isError: boolean;
  setActive: (profileId: string) => void;
}

/**
 * Hồ sơ mà các màn của người bệnh đang nói tới. Một nguồn duy nhất cho thanh
 * bên, màn "Hôm nay" và thẻ sức khỏe, để không màn nào hiểu "đang xem ai" khác
 * màn nào.
 */
export function useActiveProfile(): ActiveProfileView {
  const { data: profiles = [], isLoading, isError } = useGetProfiles();
  const activeId = useActiveProfileStore((state) => state.activeProfileId);
  const setActiveProfileId = useActiveProfileStore((state) => state.setActiveProfileId);
  const active =
    profiles.find((profile) => profile.id === activeId) ?? profiles.find(isOwnProfile) ?? profiles[0] ?? null;
  return { profiles, active, isLoading, isError, setActive: setActiveProfileId };
}
