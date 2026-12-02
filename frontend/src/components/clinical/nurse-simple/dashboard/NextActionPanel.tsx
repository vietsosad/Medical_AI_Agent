"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import { AlertTriangle, ArrowRight, ChevronRight } from "lucide-react";

import { esiTheme } from "@/components/clinical/nurse-simple/esi-theme";
import {
  WAIT_WARNING_MINUTES,
  formatWait,
  waitingMinutes,
} from "@/components/clinical/nurse-simple/wait-time";
import { nurseQueueHref } from "@/lib/agent-mode";
import { DURATION, EASE_OUT, staggerDelay } from "@/lib/motion";
import { cn } from "@/lib/utils";
import { useSimpleNurseQueue } from "@/queries/useSimpleNurseQueries";
import { useAuthStore } from "@/store/useAuthStore";
import type { SimpleNurseDashboardDTO, SimpleNurseQueueItemDTO } from "@/types/simple-nurse";

/** Đủ rộng để đếm cả hàng chờ của một ca trực; máy chủ cho tối đa 100 ca một trang. */
const ACTION_QUERY = { bucket: "QUEUE", page: 1, pageSize: 100 } as const;

export interface ActionCounts {
  flaggedFree: number;
  flaggedLongest: number | null;
  longWait: number;
  longestWait: number | null;
  mine: number;
}

/**
 * Đếm việc cần làm từ hàng chờ. Hàm thuần: thứ tự đã do máy chủ sắp (cờ khẩn và
 * ESI 1 trước, rồi ESI 2 đến 5, cùng mức thì chờ lâu hơn đứng trước), ở đây chỉ
 * đếm, không sắp lại.
 */
export function countActions(
  items: readonly SimpleNurseQueueItemDTO[],
  me: string | null | undefined,
  minutesOf: (iso: string) => number = waitingMinutes,
): ActionCounts {
  const minutes = items.map((item) => minutesOf(item.waiting_since));
  const flaggedFree = items.filter((item) => item.attention_required && !item.assigned_nurse_id);
  const flaggedWaits = flaggedFree.map((item) => minutesOf(item.waiting_since));
  const longWaits = minutes.filter((m) => m >= WAIT_WARNING_MINUTES);
  return {
    flaggedFree: flaggedFree.length,
    flaggedLongest: flaggedWaits.length ? Math.max(...flaggedWaits) : null,
    longWait: longWaits.length,
    longestWait: minutes.length ? Math.max(...minutes) : null,
    mine: me ? items.filter((item) => item.assigned_nurse_id === me).length : 0,
  };
}

/** Ca nên nhận tiếp: ca chưa ai nhận đứng đầu theo thứ tự của hàng chờ. */
export function nextCaseOf(items: readonly SimpleNurseQueueItemDTO[]): SimpleNurseQueueItemDTO | null {
  return items.find((item) => !item.assigned_nurse_id) ?? null;
}

function whyFirst(item: SimpleNurseQueueItemDTO): string {
  if (item.attention_required) {
    const stillTalking = item.session_status === "ACTIVE" ? ", khi người bệnh vẫn đang trò chuyện" : "";
    return `Bộ lọc khẩn cấp đã gắn cờ${stillTalking}. Ca có cờ luôn được xếp như ESI 1 nhưng không mang mức ESI nào.`;
  }
  if (item.ai_proposed_esi === null) {
    return "Chưa đủ dữ liệu để trợ lý đề xuất mức; ca đứng đầu những ca cùng nhóm vì đã chờ lâu nhất.";
  }
  return `Mức khẩn nhất đang chờ là ESI ${item.ai_proposed_esi}; trong cùng mức, ca chờ lâu hơn đứng trước.`;
}

interface CounterProps {
  value: number;
  label: string;
  sub: string;
  tone: "rose" | "amber" | "brand" | "slate";
  index: number;
}

const TONE: Record<CounterProps["tone"], string> = {
  rose: "bg-rose-600",
  amber: "bg-amber-500",
  brand: "bg-brand",
  slate: "bg-slate-400",
};

function Counter({ value, label, sub, tone, index }: CounterProps) {
  return (
    <motion.li
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: DURATION.base, ease: EASE_OUT, delay: staggerDelay(index, 0.1) }}
    >
      <Link
        href={nurseQueueHref()}
        className="flex h-full min-h-28 flex-col gap-1 rounded-2xl border border-border bg-card p-4 transition duration-[180ms] hover:-translate-y-0.5 hover:border-brand-edge hover:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
      >
        <span className="flex items-center justify-between">
          <span aria-hidden="true" className={cn("size-2 rounded-sm", TONE[tone])} />
          <ChevronRight className="size-4 text-muted-foreground" aria-hidden="true" />
        </span>
        <span className="text-3xl font-bold tabular-nums leading-tight tracking-tight text-foreground">{value}</span>
        <span className="text-sm font-semibold leading-5 text-foreground">{label}</span>
        <span className="text-sm leading-5 text-muted-foreground">{sub}</span>
      </Link>
    </motion.li>
  );
}

/**
 * "Cần làm ngay": phần đầu tiên điều dưỡng thấy khi vào ca. Một thẻ ca nên
 * nhận tiếp, có lý do vì sao ca đó đứng đầu và đúng một nút chính; bên cạnh là
 * bốn con số việc cần làm, mỗi con số dẫn tới hàng chờ.
 */
export function NextActionPanel({ dashboard }: { dashboard: SimpleNurseDashboardDTO }) {
  const me = useAuthStore((state) => state.user?.id);
  const queue = useSimpleNurseQueue(ACTION_QUERY);
  const items = queue.data?.items ?? [];
  const next = nextCaseOf(items);
  const counts = countActions(items, me);

  const counters: Omit<CounterProps, "index">[] = [
    {
      value: counts.flaggedFree,
      label: "ca cờ khẩn chưa ai nhận",
      sub: counts.flaggedLongest !== null ? `Lâu nhất: ${formatWait(counts.flaggedLongest)}` : "Không có ca nào",
      tone: "rose",
    },
    {
      value: counts.longWait,
      label: `ca chờ quá ${WAIT_WARNING_MINUTES} phút`,
      sub: counts.longestWait !== null ? `Lâu nhất: ${formatWait(counts.longestWait)}` : "Hàng chờ trống",
      tone: "amber",
    },
    { value: counts.mine, label: "ca bạn đang xử lý dở", sub: "Ca đã nhận, chưa chốt mức", tone: "brand" },
    { value: dashboard.parked, label: "ca tạm gác cần xem lại", sub: "Kèm lý do đã ghi khi tạm gác", tone: "slate" },
  ];

  return (
    <section aria-labelledby="next-action-title" className="flex flex-col gap-4">
      <h2 id="next-action-title" className="text-lg font-bold text-foreground">Cần làm ngay</h2>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
        {queue.isLoading ? (
          <div aria-busy="true" aria-label="Đang tải ca nên nhận tiếp" className="skeleton-sweep relative h-64 overflow-hidden rounded-2xl bg-muted" />
        ) : next ? (
          <NextCaseCard item={next} />
        ) : (
          <div className="flex min-h-48 flex-col justify-center gap-2 rounded-2xl border border-border bg-card p-6">
            <p className="text-lg font-semibold text-foreground">Không có ca nào chờ nhận</p>
            <p className="text-sm leading-6 text-muted-foreground">Ca mới sẽ hiện ở đây ngay khi người bệnh gửi bản tóm tắt.</p>
          </div>
        )}
        <ul className="grid grid-cols-2 gap-4">
          {counters.map((counter, index) => (
            <Counter key={counter.label} {...counter} index={index} />
          ))}
        </ul>
      </div>
    </section>
  );
}

function NextCaseCard({ item }: { item: SimpleNurseQueueItemDTO }) {
  const minutes = waitingMinutes(item.waiting_since);
  const flagged = Boolean(item.attention_required);
  const theme = esiTheme(item.ai_proposed_esi);
  const meta = [
    item.patient_name,
    item.session_status === "ACTIVE" ? "đang trò chuyện" : `${item.turn_count} lượt hội thoại`,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <motion.article
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: DURATION.gentle, ease: EASE_OUT }}
      aria-labelledby="next-case-title"
      className="flex flex-col overflow-hidden rounded-2xl border border-border bg-card"
    >
      <div
        className={cn(
          "flex flex-wrap items-center justify-between gap-2 border-b px-6 py-2",
          flagged
            ? "border-rose-100 bg-rose-50 text-rose-900 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-100"
            : "border-border bg-muted/50 text-foreground",
        )}
      >
        <span className="inline-flex items-center gap-2 text-sm font-bold">
          {flagged && <AlertTriangle className="size-4" aria-hidden="true" />}
          Ca tiếp theo nên nhận · {flagged ? "Cờ khẩn" : item.ai_proposed_esi ? `ESI ${item.ai_proposed_esi} · ${theme.label}` : theme.label}
        </span>
        <span className="text-sm">
          Chờ <strong className="font-bold tabular-nums">{formatWait(minutes)}</strong> · chưa ai nhận
        </span>
      </div>
      <div className="flex flex-col gap-4 p-6">
        <div className="flex flex-col gap-1">
          <h3 id="next-case-title" className="line-clamp-2 text-xl font-bold leading-7 text-foreground">
            {item.initial_message.trim() || "Chưa có mô tả triệu chứng"}
          </h3>
          {meta && <p className="text-sm text-muted-foreground">{meta}</p>}
        </div>
        <p className="text-sm leading-6 text-muted-foreground">
          <strong className="font-semibold text-foreground">Vì sao đứng đầu:</strong> {whyFirst(item)}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            href={`/clinical/cases-pilot/${item.session_id}`}
            className="inline-flex min-h-12 items-center gap-2 rounded-xl bg-brand px-6 text-base font-bold text-brand-foreground transition-colors duration-[180ms] hover:bg-brand-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-2"
          >
            Mở ca để nhận
            <ArrowRight className="size-5" aria-hidden="true" />
          </Link>
          <Link
            href={nurseQueueHref()}
            className="inline-flex min-h-12 items-center rounded-xl border border-border px-4 text-base font-semibold text-foreground transition-colors duration-[180ms] hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
          >
            Xem cả hàng chờ
          </Link>
        </div>
      </div>
    </motion.article>
  );
}
