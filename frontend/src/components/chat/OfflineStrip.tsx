"use client";

import React from "react";
import { AnimatePresence, motion } from "framer-motion";
import { PhoneCall, WifiOff } from "lucide-react";

import { useOnlineStatus } from "@/hooks/useOnlineStatus";
import { DURATION, EASE_OUT } from "@/lib/motion";

/**
 * Dải báo mất mạng ở màn sàng lọc, hiện ngay khi trình duyệt mất kết nối.
 *
 * Lúc này không có bộ sàng lọc nào đọc được lời người bệnh, nên màn hình phải
 * tự nói việc cần làm: có dấu hiệu nguy kịch thì gọi 115, và cuộc gọi đó không
 * cần Internet. Có mạng lại thì dải tự rút đi.
 */
export function OfflineStrip() {
  const online = useOnlineStatus();
  return (
    <AnimatePresence initial={false}>
      {!online && (
        <motion.div
          key="offline-strip"
          role="alert"
          aria-live="assertive"
          initial={{ height: 0, opacity: 0 }}
          animate={{ height: "auto", opacity: 1 }}
          exit={{ height: 0, opacity: 0 }}
          transition={{ duration: DURATION.base, ease: EASE_OUT }}
          className="shrink-0 overflow-hidden border-t border-rose-300 bg-rose-100 dark:border-rose-800 dark:bg-rose-950/60"
        >
          <div className="flex flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
            <div className="flex min-w-0 flex-1 basis-64 items-start gap-2">
              <WifiOff className="mt-0.5 size-5 shrink-0 text-rose-700 dark:text-rose-300" aria-hidden="true" />
              <div className="min-w-0 text-sm leading-6 text-rose-900 dark:text-rose-100">
                <p className="font-bold">Mất kết nối mạng. Trợ lý chưa đọc được tin của bạn.</p>
                <p>
                  Khó thở nặng, đau ngực dữ dội, ngất hoặc yếu liệt đột ngột: gọi 115 ngay. Cuộc gọi không cần
                  Internet.
                </p>
              </div>
            </div>
            <a
              href="tel:115"
              aria-label="Gọi Tổng đài Cấp cứu Quốc gia 115"
              className="flex min-h-12 shrink-0 items-center gap-2 rounded-xl bg-rose-700 px-4 text-base font-extrabold text-white transition-colors hover:bg-rose-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 focus-visible:ring-offset-2"
            >
              <PhoneCall className="size-5 shrink-0" aria-hidden="true" />
              Gọi 115
            </a>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
