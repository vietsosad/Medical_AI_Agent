"use client";

import { useSyncExternalStore } from "react";

function subscribeMinute(onChange: () => void): () => void {
  const timer = window.setInterval(onChange, 60_000);
  return () => window.clearInterval(timer);
}

function currentMinute(): number {
  return Math.floor(Date.now() / 60_000) * 60_000;
}

function serverMinute(): number {
  return 0;
}

/**
 * Giờ của người dùng, làm tròn xuống đầu phút, đọc qua `useSyncExternalStore`
 * nên giữ nguyên giữa các lần dựng trong cùng một phút. Máy chủ trả 0: chỗ
 * nào cần "hôm nay" thì chờ tới khi có giờ thật mới hiện.
 */
export function useMinuteClock(): number {
  return useSyncExternalStore(subscribeMinute, currentMinute, serverMinute);
}
