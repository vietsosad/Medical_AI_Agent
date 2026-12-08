"use client";

import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, Copy, FileDown, LoaderCircle, MapPin } from "lucide-react";
import { toast } from "sonner";

import { esiTheme } from "@/components/clinical/nurse-simple/esi-theme";
import { NEARBY_FACILITIES_ANCHOR } from "@/components/patient/care/follow-up-anchor";
import { carePlanFor, RETURN_NOW_SIGNS, type ChecklistItem } from "@/lib/care-plan";
import { DURATION, EASE_IN_OUT, EASE_OUT } from "@/lib/motion";
import { cn } from "@/lib/utils";
import { simpleTriageService } from "@/services/simple-triage.service";
import { useCarePlanStore } from "@/store/useCarePlanStore";
import type { EsiLevel } from "@/types/clinical-history";

const EMPTY: ChecklistItem["key"][] = [];

/** Chu vi vòng tiến độ bán kính 20. */
const RING = 2 * Math.PI * 20;

/** Mốc vào của từng phần (giây), theo bảng "Nhịp chuyển động" trên canvas. */
const BEAT = { step1: 0.35, step2: 0.7, step3: 1.05, checklist: 0.9, code: 1.5, returnNow: 1.4 } as const;

function delay(seconds: number): React.CSSProperties {
  return { animationDelay: `${seconds}s` };
}

/** Một tick tự vẽ: nét check chạy theo stroke-dashoffset. */
function CheckMark({ on, className }: { on: boolean; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true" className={className}>
      <path
        d="M20 6 9 17l-5-5"
        stroke="currentColor"
        strokeWidth={3.5}
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeDasharray={24}
        style={{ strokeDashoffset: on ? 0 : 24 }}
        className="transition-[stroke-dashoffset] duration-[280ms] ease-out motion-reduce:transition-none"
      />
    </svg>
  );
}

type NodeState = "done" | "current" | "upcoming";

/** Nút số trên vạch: việc đang chờ người bệnh có vòng sóng lan ra. */
function StepNode({ value, state, at }: { value: number; state: NodeState; at: number }) {
  return (
    <span aria-hidden="true" className="care-pop relative z-[1] size-10 shrink-0" style={delay(at)}>
      {state === "current" && <span className="care-ripple bg-brand/40" />}
      <span
        className={cn(
          "absolute inset-0 flex items-center justify-center rounded-full border-2 text-base font-extrabold transition-colors duration-[280ms]",
          state === "done" && "border-brand bg-brand text-brand-foreground",
          state === "current" && "border-brand bg-card text-brand",
          state === "upcoming" && "border-border bg-muted text-muted-foreground",
        )}
      >
        {value}
      </span>
    </span>
  );
}

/** Đoạn vạch nối hai việc: nét đứt là đường chưa đi, vạch xanh mọc khi đã qua. */
function Connector({ filled, at, walker }: { filled: boolean; at: number; walker: boolean }) {
  return (
    <span aria-hidden="true" className="absolute top-11 bottom-1 left-[19px] w-0.5 care-track-y">
      <motion.span
        className="absolute inset-y-0 -left-px w-1 origin-top rounded-full bg-brand"
        initial={{ scaleY: 0 }}
        animate={{ scaleY: filled ? 1 : 0 }}
        transition={{ duration: 0.7, ease: EASE_IN_OUT, delay: at }}
      >
        {walker && filled && (
          <span className="care-walk-y absolute -left-1 size-3 rounded-full bg-teal-300 shadow-[0_0_0_4px_rgb(94_234_212/0.35)]" />
        )}
      </motion.span>
    </span>
  );
}

function StepLabel({ children }: { children: React.ReactNode }) {
  return <span className="text-xs font-extrabold uppercase tracking-wider text-brand">{children}</span>;
}

/**
 * Bản đồ nhỏ trang trí: một vạch đường vẽ từ chỗ bạn tới ghim đích. Hình kéo
 * giãn theo bề ngang thẻ nên vạch hiện dần bằng màn mở (care-wipe), không dùng
 * nét đứt theo pathLength vốn để lại khoảng hở khi thẻ rộng.
 */
function MiniRoute() {
  return (
    <div aria-hidden="true" className="wf-floor relative h-28 overflow-hidden rounded-2xl border border-brand-edge">
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="care-wipe absolute inset-0 size-full">
        <path
          d="M8 80 C 30 80, 32 38, 50 40 S 74 64, 86 26"
          fill="none"
          stroke="var(--brand)"
          strokeWidth={4}
          strokeLinecap="round"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
      <span className="absolute top-[80%] left-[8%] size-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-4 border-brand bg-card" />
      <span className="absolute top-[12%] left-[4%] rounded-full bg-card px-2 py-0.5 text-xs font-bold text-brand-ink">
        Bạn
      </span>
      <span className="absolute top-[26%] left-[86%] size-7 -translate-x-1/2 -translate-y-full">
        <span className="care-ripple bg-teal-400/60" style={delay(2.2)} />
        <MapPin className="care-pop relative size-7 fill-brand text-card" strokeWidth={1.5} style={delay(2.1)} />
      </span>
    </div>
  );
}

function DownloadSummaryButton({ sessionId }: { sessionId: string }) {
  const [busy, setBusy] = useState(false);
  const download = async () => {
    setBusy(true);
    try {
      await simpleTriageService.downloadPdf(sessionId);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Không thể tạo phiếu lúc này.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <button
      type="button"
      onClick={() => void download()}
      disabled={busy}
      className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-border bg-card px-4 text-sm font-semibold text-foreground transition duration-[180ms] hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand active:scale-[0.97] disabled:opacity-60 motion-reduce:active:scale-100"
    >
      {busy ? (
        <LoaderCircle className="size-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
      ) : (
        <FileDown className="size-4" aria-hidden="true" />
      )}
      Tải phiếu PDF
    </button>
  );
}

function CopyCodeButton({ code }: { code: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setCopied(false), 2000);
    } catch {
      toast.error("Không sao chép được. Bạn có thể đọc mã trên màn hình.");
    }
  };
  return (
    <button
      type="button"
      onClick={() => void copy()}
      className={cn(
        "inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-xl px-4 text-base font-bold text-white transition duration-[180ms] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-2 focus-visible:ring-offset-card active:scale-[0.97] motion-reduce:active:scale-100",
        copied ? "bg-emerald-700" : "bg-brand hover:bg-brand-strong",
      )}
    >
      {copied ? <CheckMark on className="size-5" /> : <Copy className="size-5" aria-hidden="true" />}
      <span aria-live="polite">{copied ? "Đã chép mã" : "Sao chép mã ca"}</span>
    </button>
  );
}

export interface CarePlanCardProps {
  sessionId: string;
  /** Mức điều dưỡng đã chốt: kế hoạch chỉ dựng từ quyết định của người. */
  finalEsi: EsiLevel;
  /** Thuốc đang dùng trong hồ sơ của người được khám, để nhắc mang theo. */
  medications?: readonly string[] | null;
  className?: string;
}

/**
 * "Kế hoạch của bạn" ở Quầy kết quả: ba việc nối bằng một vạch xanh (đi đâu,
 * mang gì, nói gì ở quầy) và các dấu hiệu phải gọi 115. Chỉ hiện khi điều
 * dưỡng đã chốt mức ưu tiên. Vạch đi tới việc đang chờ: soạn đủ đồ mang theo
 * thì vạch mọc tiếp tới phiếu đến quầy.
 *
 * Không có nút gọi 115 riêng: với ESI 1/2 thẻ kết quả phía trên đã có, hai
 * nút gọi trên một màn chỉ làm rối.
 */
export function CarePlanCard({ sessionId, finalEsi, medications, className }: CarePlanCardProps) {
  const plan = carePlanFor(finalEsi, sessionId, medications);
  const theme = esiTheme(plan.esi);
  const checked = useCarePlanStore((state) => state.checked[sessionId] ?? EMPTY);
  const toggle = useCarePlanStore((state) => state.toggle);
  const total = plan.checklist.length;
  const doneCount = plan.checklist.filter((item) => checked.includes(item.key)).length;
  const ready = doneCount === total;

  return (
    <div className={cn("flex flex-col gap-4", className)}>
      <section
        aria-labelledby="care-plan-title"
        className="flex flex-col gap-6 overflow-hidden rounded-3xl border border-border bg-card p-4 sm:p-6"
      >
        {/* Trên điện thoại câu mô tả xuống hàng dưới, chạy hết bề ngang, để tên
            khối và dòng "đã chốt" nằm gọn một dòng cạnh con dấu. */}
        <header className="care-rise grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-4 gap-y-3 sm:gap-y-1">
          <span
            className={cn(
              "care-stamp flex size-16 shrink-0 flex-col items-center justify-center rounded-[18px] border-2 sm:row-span-2 sm:size-[72px] sm:rounded-[20px]",
              theme.chip,
            )}
          >
            <span className="text-xs font-extrabold tracking-wider">ESI</span>
            <span className="text-2xl leading-8 font-extrabold sm:text-3xl">{plan.esi}</span>
          </span>
          <div className="flex min-w-0 flex-col gap-0.5 sm:self-end">
            <span className="text-sm font-bold text-brand">Điều dưỡng đã chốt</span>
            <h2 id="care-plan-title" className="text-xl leading-7 font-extrabold tracking-tight text-foreground sm:text-2xl sm:leading-8">
              Kế hoạch của bạn
            </h2>
          </div>
          <p className="col-span-2 text-sm leading-6 text-muted-foreground sm:col-span-1 sm:col-start-2 sm:self-start">
            Mức ưu tiên {plan.esi} · {theme.label}. Ba việc, theo đúng thứ tự.
          </p>
        </header>

        <ol className="flex flex-col">
          <li className="relative flex gap-4 pb-6">
            <StepNode value={1} state="done" at={BEAT.step1} />
            <Connector filled at={0.3} walker={!ready} />
            <div className="care-rise flex min-w-0 flex-1 flex-col gap-3" style={delay(BEAT.step1 + 0.05)}>
              <div className="flex flex-col gap-1">
                <StepLabel>Bước 1 · Đi đâu</StepLabel>
                <h3 className="text-lg leading-6 font-extrabold text-foreground">{plan.goTitle}</h3>
                <p className="text-sm leading-6 text-muted-foreground">{plan.goDetail}</p>
              </div>
              {plan.pointsToFacilities && (
                <>
                  <MiniRoute />
                  <a
                    href={`#${NEARBY_FACILITIES_ANCHOR}`}
                    className="group inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-brand-edge bg-brand-soft px-4 text-sm font-bold text-brand-ink transition duration-[180ms] hover:bg-brand-soft/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand active:scale-[0.97] motion-reduce:active:scale-100"
                  >
                    <MapPin className="size-4" aria-hidden="true" />
                    Cơ sở y tế gần bạn
                    <ArrowRight
                      className="size-4 transition-transform duration-[180ms] group-hover:translate-x-1 motion-reduce:transition-none"
                      aria-hidden="true"
                    />
                  </a>
                </>
              )}
            </div>
          </li>

          <li className="relative flex gap-4 pb-6">
            <StepNode value={2} state={ready ? "done" : "current"} at={BEAT.step2} />
            <Connector filled={ready} at={0} walker={ready} />
            <div className="care-rise flex min-w-0 flex-1 flex-col gap-3" style={delay(BEAT.step2 + 0.05)}>
              <div className="flex items-center justify-between gap-4">
                <div className="flex min-w-0 flex-col gap-1">
                  <StepLabel>Bước 2 · Mang theo</StepLabel>
                  <h3 className="text-lg leading-6 font-extrabold text-foreground">{plan.checklistTitle}</h3>
                  <span className="text-sm font-semibold text-muted-foreground">
                    {doneCount}/{total} đã chuẩn bị
                  </span>
                </div>
                <span aria-hidden="true" className="relative size-14 shrink-0">
                  <svg viewBox="0 0 52 52" className="size-full -rotate-90">
                    <circle cx="26" cy="26" r="20" fill="none" stroke="var(--border)" strokeWidth={6} />
                    <circle
                      cx="26"
                      cy="26"
                      r="20"
                      fill="none"
                      stroke="var(--brand)"
                      strokeWidth={6}
                      strokeLinecap="round"
                      strokeDasharray={RING}
                      style={{ strokeDashoffset: RING * (1 - doneCount / total) }}
                      className="transition-[stroke-dashoffset] duration-700 ease-out motion-reduce:transition-none"
                    />
                  </svg>
                  <span className="absolute inset-0 flex items-center justify-center text-sm font-extrabold text-brand-ink">
                    {doneCount}/{total}
                  </span>
                </span>
              </div>

              <ul className="flex flex-col gap-1">
                {plan.checklist.map((item, index) => {
                  const id = `care-plan-${sessionId}-${item.key}`;
                  const isChecked = checked.includes(item.key);
                  return (
                    <li
                      key={item.key}
                      className="care-rise flex flex-wrap items-center justify-between gap-2"
                      style={delay(BEAT.checklist + index * 0.05)}
                    >
                      <label
                        htmlFor={id}
                        className={cn(
                          "flex min-h-11 flex-1 cursor-pointer items-start gap-3 rounded-xl p-2 transition-colors duration-[280ms]",
                          isChecked ? "bg-brand-soft" : "hover:bg-muted/60",
                        )}
                      >
                        <input
                          id={id}
                          type="checkbox"
                          checked={isChecked}
                          onChange={() => toggle(sessionId, item.key)}
                          className="peer sr-only"
                        />
                        <span
                          aria-hidden="true"
                          className={cn(
                            "mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-lg border-2 text-white transition-colors duration-[180ms] peer-focus-visible:ring-2 peer-focus-visible:ring-brand peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-card",
                            isChecked ? "border-brand bg-brand" : "border-slate-400 bg-card dark:border-slate-500",
                          )}
                        >
                          <CheckMark on={isChecked} className="size-3.5" />
                        </span>
                        <span className="flex flex-col">
                          <span
                            className={cn(
                              "text-base leading-6 font-semibold transition-colors duration-[280ms]",
                              isChecked ? "text-brand-ink" : "text-foreground",
                            )}
                          >
                            {item.label}
                          </span>
                          {item.detail && <span className="text-sm leading-6 text-muted-foreground">{item.detail}</span>}
                        </span>
                      </label>
                      {item.key === "summary" && <DownloadSummaryButton sessionId={sessionId} />}
                    </li>
                  );
                })}
              </ul>

              <AnimatePresence initial={false}>
                {ready && (
                  <motion.p
                    key="ready"
                    role="status"
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: DURATION.base, ease: EASE_OUT }}
                    className="relative overflow-hidden rounded-xl bg-brand px-4 py-3 text-sm font-bold text-brand-foreground"
                  >
                    Đủ đồ rồi. Bước tiếp theo: đưa phiếu ở quầy.
                    <span
                      aria-hidden="true"
                      className="care-shine absolute inset-y-0 left-0 w-2/5 bg-gradient-to-r from-transparent via-white/35 to-transparent"
                    />
                  </motion.p>
                )}
              </AnimatePresence>
            </div>
          </li>

          <li className="relative flex gap-4">
            <StepNode value={3} state={ready ? "current" : "upcoming"} at={BEAT.step3} />
            <div
              className="care-rise flex min-w-0 flex-1 flex-col drop-shadow-[0_8px_16px_rgb(15_23_42/0.08)]"
              style={delay(BEAT.step3 + 0.05)}
            >
              <div className="rounded-t-2xl bg-teal-900 p-4 text-white dark:bg-teal-950">
                <span className="text-xs font-extrabold tracking-wider text-teal-200 uppercase">
                  Bước 3 · Phiếu đến quầy
                </span>
                <h3 className="sr-only">Nói với quầy tiếp đón</h3>
                <p className="mt-2 text-base leading-6">“{plan.deskScript}”</p>
              </div>
              {/* Đường xé của tấm phiếu: hai khuyết tròn cùng màu nền thẻ. */}
              <div aria-hidden="true" className="relative h-4 bg-background">
                <span className="absolute top-0 -left-2 size-4 rounded-full bg-card" />
                <span className="absolute top-0 -right-2 size-4 rounded-full bg-card" />
                <span className="absolute inset-x-4 top-[7px] border-t-2 border-dashed border-border" />
              </div>
              <div className="flex flex-col gap-3 rounded-b-2xl bg-background px-4 pt-1 pb-4">
                <span className="sr-only">{plan.caseCode}</span>
                <span aria-hidden="true" className="flex justify-center gap-1">
                  {plan.caseCode.split("").map((char, index) => (
                    <span
                      key={`${index}-${char}`}
                      className="care-pop flex h-10 w-8 items-center justify-center rounded-lg border border-brand-edge bg-brand-soft font-mono text-xl font-extrabold text-brand-ink"
                      style={delay(BEAT.code + index * 0.06)}
                    >
                      {char}
                    </span>
                  ))}
                </span>
                <CopyCodeButton code={plan.caseCode} />
              </div>
            </div>
          </li>
        </ol>
      </section>

      <section
        aria-labelledby="return-now-title"
        className="care-rise flex flex-col gap-3 rounded-3xl border-2 border-rose-200 bg-rose-50 p-4 dark:border-rose-900 dark:bg-rose-950/40"
        style={delay(BEAT.returnNow)}
      >
        <h2
          id="return-now-title"
          className="flex items-center gap-3 text-base font-extrabold text-rose-900 dark:text-rose-100"
        >
          <span aria-hidden="true" className="relative size-3 shrink-0">
            <span className="care-ripple bg-rose-500" />
            <span className="absolute inset-0 rounded-full bg-rose-600" />
          </span>
          {plan.returnTitle}
        </h2>
        <ul className="flex list-disc flex-col gap-1 pl-6 text-sm leading-6 text-rose-950 marker:text-rose-500 dark:text-rose-100">
          {RETURN_NOW_SIGNS.map((sign) => (
            <li key={sign.key}>{sign.text}</li>
          ))}
        </ul>
      </section>
    </div>
  );
}
