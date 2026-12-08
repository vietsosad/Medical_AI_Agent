import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

import type { ChecklistItem } from "@/lib/care-plan";

type ChecklistKey = ChecklistItem["key"];

/**
 * Dấu tích "đã chuẩn bị" của danh sách mang theo, theo từng ca. Chỉ là trạng
 * thái giao diện của chính máy này (frontend-rules §3.2): không phải dữ liệu
 * lâm sàng, không gửi lên máy chủ, mất đi thì người bệnh chỉ phải tích lại.
 */
interface CarePlanState {
  checked: Record<string, ChecklistKey[]>;
  toggle: (sessionId: string, key: ChecklistKey) => void;
}

/** Giữ dấu tích của tối đa chừng này ca gần nhất, để bộ nhớ không phình mãi. */
const MAX_REMEMBERED_CASES = 20;

export const useCarePlanStore = create<CarePlanState>()(
  persist(
    (set) => ({
      checked: {},
      toggle: (sessionId, key) =>
        set((state) => {
          const current = state.checked[sessionId] ?? [];
          const next = current.includes(key) ? current.filter((item) => item !== key) : [...current, key];
          const rest = Object.entries(state.checked).filter(([id]) => id !== sessionId);
          const kept = rest.slice(Math.max(0, rest.length - (MAX_REMEMBERED_CASES - 1)));
          return { checked: { ...Object.fromEntries(kept), [sessionId]: next } };
        }),
    }),
    { name: "medtriage-care-plan", storage: createJSONStorage(() => localStorage), version: 1 },
  ),
);
