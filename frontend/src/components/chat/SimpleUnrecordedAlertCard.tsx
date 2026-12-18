"use client";

import React from "react";
import { motion } from "framer-motion";
import { PhoneCall, RefreshCw, ShieldAlert } from "lucide-react";

import { dropVariants } from "@/lib/motion";

/**
 * ADR-0002: một tin có dấu hiệu nguy kịch mà máy chủ chưa ghi được (cơ sở dữ
 * liệu lỗi). Máy chủ vẫn trả lời hướng dẫn gọi 115, nhưng lượt này sẽ không có
 * trong hội thoại đã lưu, nên thẻ đọc thẳng câu trả lời đó thay vì chờ bản
 * ghi. Thẻ không nói "đã chuyển cho điều dưỡng": việc đó chưa xảy ra. "Gửi
 * lại" dùng đúng mã tin cũ, nên lần gửi lại không tạo ra ca thứ hai.
 *
 * Màu đỏ và `aria-live="assertive"` theo luật cảnh báo nguy kịch; nút 115 đứng
 * trước nút gửi lại vì việc gọi không được chờ một lần thử có thể lại hỏng.
 */
export function SimpleUnrecordedAlertCard({ guidance, onRetry }: { guidance: string; onRetry: () => void }) {
  const paragraphs = guidance
    .split("\n\n")
    .map((paragraph) => paragraph.trim())
    .filter(Boolean);

  return (
    <motion.div
      variants={dropVariants}
      initial="hidden"
      animate="visible"
      role="alert"
      aria-live="assertive"
      className="rounded-2xl border border-rose-300 bg-rose-50 p-4 text-rose-950 sm:p-6 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-100"
    >
      <p className="flex items-center gap-2 text-base font-extrabold">
        <ShieldAlert className="size-5 shrink-0" aria-hidden="true" />
        Hệ thống chưa ghi nhận được tin nhắn này
      </p>
      {paragraphs.map((paragraph) => (
        <p key={paragraph} className="mt-2 text-base leading-7">
          {paragraph}
        </p>
      ))}
      <div className="mt-4 flex flex-col gap-2 sm:flex-row">
        <a
          href="tel:115"
          aria-label="Gọi Tổng đài Cấp cứu Quốc gia 115"
          className="ring-pulse flex min-h-12 items-center justify-center gap-2 rounded-xl bg-rose-700 px-6 text-base font-extrabold text-white transition-colors hover:bg-rose-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 focus-visible:ring-offset-2"
        >
          <PhoneCall className="size-5 shrink-0" aria-hidden="true" />
          Gọi 115 ngay
        </a>
        <motion.button
          type="button"
          onClick={onRetry}
          whileTap={{ scale: 0.97 }}
          className="flex min-h-12 items-center justify-center gap-2 rounded-xl border border-rose-300 bg-card px-4 text-base font-bold text-rose-900 transition-colors hover:bg-rose-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 focus-visible:ring-offset-2 dark:border-rose-800 dark:text-rose-100 dark:hover:bg-rose-900"
        >
          <RefreshCw className="size-5 shrink-0" aria-hidden="true" />
          Gửi lại tin nhắn
        </motion.button>
      </div>
    </motion.div>
  );
}
