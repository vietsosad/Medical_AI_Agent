"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { AnimatePresence, motion } from "framer-motion";
import { Controller, useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowRight, Check, PhoneCall, TrendingUp, TriangleAlert, X } from "lucide-react";

import { FOLLOW_UP_ANCHOR } from "@/components/patient/care/follow-up-anchor";
import { FOLLOW_UP_TONE, FollowUpStripBar, HeartTrace, PulseGlyph } from "@/components/patient/care/follow-up-visuals";
import { useMinuteClock } from "@/components/patient/care/use-minute-clock";
import { formatDateTime, parseDate } from "@/components/patient/history-model";
import {
  CARE_SETTINGS,
  CARE_SETTING_LABEL,
  FOLLOW_UP_STATUSES,
  FOLLOW_UP_STATUS_LABEL,
  followUpLabel,
  followUpStrip,
} from "@/lib/care-plan";
import { DURATION, EASE_OUT } from "@/lib/motion";
import { cn } from "@/lib/utils";
import { useSimpleFollowUps, useSubmitSimpleFollowUp } from "@/queries/useSimpleTriageQueries";
import { FOLLOW_UP_NOTE_MAX, followUpFormSchema, type FollowUpFormValues } from "@/schemas/simple-follow-up.schema";
import type { FollowUpStatus, SimpleFollowUpOutcomeDTO } from "@/types/simple-follow-up";

const NEUTRAL_DRAFT = "Tình trạng của tôi nặng hơn so với lần khai báo trước.";

function isFollowUpStatus(value: string | null): value is FollowUpStatus {
  return value !== null && (FOLLOW_UP_STATUSES as readonly string[]).includes(value);
}

/** Lối "sàng lọc lại": mở phiên mới với ghi chú làm bản nháp, người bệnh vẫn tự bấm gửi. */
export function retriageHref(note: string | null, profileId: string | null): string {
  const params = new URLSearchParams();
  params.set("draft", note?.trim() || NEUTRAL_DRAFT);
  if (profileId) params.set("for", profileId);
  return `/triage-pilot?${params.toString()}`;
}

const SAFETY_PREFIX = /^Lưu ý an toàn:\s*/;

/** Lớp phủ đã có tiêu đề "Lưu ý an toàn": bỏ tiền tố trùng của câu máy chủ, viết hoa chữ đầu. */
function takeoverMessage(message: string | null): string {
  const body = (message ?? "").trim().replace(SAFETY_PREFIX, "");
  return body.charAt(0).toUpperCase() + body.slice(1);
}

/** Biểu tượng tròn của một cảnh kết quả: vòng sóng lan ra rồi biểu tượng nảy vào. */
function OutcomeBadge({ ring, fill, children }: { ring: string; fill: string; children: React.ReactNode }) {
  return (
    <span aria-hidden="true" className="relative size-16 shrink-0">
      <span className={cn("care-ripple", ring)} />
      <span className={cn("care-pop absolute inset-0 flex items-center justify-center rounded-full text-white", fill)}>
        {children}
      </span>
    </span>
  );
}

/**
 * Lớp phủ khi ghi chú trúng bộ sàng lọc cấp cứu: trượt lên phủ kín màn hình,
 * câu hướng dẫn cố định của máy chủ và một nút 115 thật to. Tiêu điểm nhảy
 * vào nút gọi; Esc hoặc "Tôi đã an toàn" thu lại thành khối cảnh báo trong
 * trang, nút gọi vẫn còn đó.
 */
function EmergencyTakeover({
  message,
  retriage,
  onDismiss,
}: {
  message: string | null;
  retriage: string;
  onDismiss: () => void;
}) {
  const callRef = useRef<HTMLAnchorElement | null>(null);
  useEffect(() => {
    callRef.current?.focus();
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onDismiss();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = previous;
      window.removeEventListener("keydown", onKey);
    };
  }, [onDismiss]);

  return createPortal(
    <section
      role="alert"
      aria-live="assertive"
      className="care-up fixed inset-0 z-[70] flex flex-col justify-center gap-6 overflow-y-auto bg-rose-800 px-6 py-8 text-white"
    >
      <div className="mx-auto flex w-full max-w-md flex-col gap-6">
        <span className="text-sm font-extrabold tracking-wider text-rose-200 uppercase">Lưu ý an toàn</span>
        <p className="text-lg leading-7 font-bold">{takeoverMessage(message)}</p>
        <div className="relative mx-auto my-2 size-44">
          <span className="care-ripple bg-rose-300/70" />
          <span className="care-ripple bg-rose-300/70" style={{ animationDelay: "1s" }} />
          {/* Được phép: ghi chú vừa trúng bộ sàng lọc cấp cứu (quy ước nút 115). */}
          <a
            ref={callRef}
            href="tel:115"
            aria-label="Gọi Tổng đài Cấp cứu Quốc gia 115"
            className="absolute inset-0 flex flex-col items-center justify-center rounded-full bg-white font-extrabold text-rose-800 transition-transform duration-[180ms] focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-white/70 focus-visible:ring-offset-4 focus-visible:ring-offset-rose-800 active:scale-[0.97] motion-reduce:active:scale-100"
          >
            <PhoneCall className="size-8" aria-hidden="true" />
            <span className="text-4xl leading-10">115</span>
            <span className="text-sm">Gọi ngay</span>
          </a>
        </div>
        {/* Xếp chồng trên điện thoại: hai nút cạnh nhau làm "Tôi đã an toàn" gãy hai dòng. */}
        <div className="flex flex-col gap-3 sm:flex-row">
          <Link
            href={retriage}
            className="flex min-h-12 items-center justify-center rounded-2xl border-2 border-rose-200 px-4 text-center text-base font-bold text-white transition-colors duration-[180ms] hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white sm:flex-1"
          >
            Sàng lọc lại
          </Link>
          <button
            type="button"
            onClick={onDismiss}
            className="flex min-h-12 items-center justify-center gap-2 rounded-2xl bg-white/15 px-4 text-base font-bold text-white transition-colors duration-[180ms] hover:bg-white/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white sm:flex-1"
          >
            <X className="size-4" aria-hidden="true" />
            Tôi đã an toàn
          </button>
        </div>
      </div>
    </section>,
    document.body,
  );
}

function OutcomeScene({
  outcome,
  profileId,
  onAgain,
}: {
  outcome: SimpleFollowUpOutcomeDTO;
  profileId: string | null;
  onAgain: () => void;
}) {
  const href = retriageHref(outcome.follow_up.note, profileId);

  if (outcome.next_step === "EMERGENCY") {
    return (
      <section
        role="status"
        className="care-slide flex flex-col gap-4 rounded-3xl border-2 border-rose-300 bg-rose-50 p-4 dark:border-rose-800 dark:bg-rose-950/40"
      >
        <p className="flex items-start gap-2 text-base leading-6 font-bold text-rose-900 dark:text-rose-100">
          <TriangleAlert className="mt-0.5 size-6 shrink-0" aria-hidden="true" />
          {outcome.safety_message}
        </p>
        <a
          href="tel:115"
          aria-label="Gọi Tổng đài Cấp cứu Quốc gia 115"
          className="ring-pulse flex min-h-14 items-center justify-center gap-2 rounded-2xl bg-rose-600 px-6 text-lg font-extrabold text-white transition-colors duration-[180ms] hover:bg-rose-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 focus-visible:ring-offset-2 focus-visible:ring-offset-background"
        >
          <PhoneCall className="size-5" aria-hidden="true" />
          Gọi 115 ngay
        </a>
        <Link
          href={href}
          className="inline-flex min-h-11 items-center justify-center gap-2 self-center rounded-xl px-4 text-sm font-semibold text-rose-900 underline underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 dark:text-rose-100"
        >
          Khi đã an toàn, sàng lọc lại với ghi chú này
        </Link>
      </section>
    );
  }

  if (outcome.next_step === "RETRIAGE") {
    return (
      <section role="status" className="care-slide flex flex-col gap-4">
        <div className="flex items-center gap-4">
          <OutcomeBadge ring="bg-amber-300/70" fill="bg-amber-500">
            <TrendingUp className="size-7" />
          </OutcomeBadge>
          <h3 className="text-xl leading-7 font-extrabold text-amber-950 dark:text-amber-100">
            Triệu chứng đã thay đổi, nên sàng lọc lại
          </h3>
        </div>
        <p className="care-rise text-base leading-6 text-muted-foreground" style={{ animationDelay: "0.1s" }}>
          Mức ưu tiên cũ được chốt theo mô tả hôm trước. Khai báo lại để điều dưỡng xem tình trạng mới. Có dấu hiệu
          nguy hiểm thì gọi 115.
        </p>
        <div
          className="care-rise flex flex-col gap-2 rounded-2xl border border-border bg-background p-4"
          style={{ animationDelay: "0.2s" }}
        >
          <span className="text-xs font-extrabold tracking-wider text-muted-foreground uppercase">
            Bản nháp cho lần sàng lọc mới
          </span>
          <p className="max-w-[90%] self-end rounded-[18px_18px_4px_18px] bg-brand px-4 py-3 text-base leading-6 text-brand-foreground">
            {outcome.follow_up.note?.trim() || NEUTRAL_DRAFT}
            <span
              aria-hidden="true"
              className="care-caret ml-0.5 inline-block h-[18px] w-0.5 translate-y-[3px] bg-teal-200"
            />
          </p>
          <span className="text-sm text-muted-foreground">Bạn đọc lại rồi tự bấm gửi. Không có gì được gửi thay bạn.</span>
        </div>
        <Link
          href={href}
          className="care-rise group inline-flex min-h-12 items-center justify-center gap-2 rounded-2xl bg-brand px-6 text-base font-extrabold text-brand-foreground transition duration-[180ms] hover:bg-brand-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-2 focus-visible:ring-offset-background active:scale-[0.97] motion-reduce:active:scale-100"
          style={{ animationDelay: "0.3s" }}
        >
          Sàng lọc lại
          <ArrowRight className="care-nudge size-5" aria-hidden="true" />
        </Link>
        <button
          type="button"
          onClick={onAgain}
          className="min-h-11 self-center rounded-xl px-4 text-sm font-semibold text-muted-foreground underline underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
        >
          Cập nhật lại
        </button>
      </section>
    );
  }

  return (
    <section role="status" className="care-slide flex flex-col gap-4">
      <div className="flex items-center gap-4">
        <OutcomeBadge ring="bg-emerald-300/70" fill="bg-emerald-600">
          <svg viewBox="0 0 24 24" fill="none" className="size-8">
            <path
              d="M20 6 9 17l-5-5"
              stroke="currentColor"
              strokeWidth={3}
              strokeLinecap="round"
              strokeLinejoin="round"
              pathLength={100}
              className="care-draw"
              style={{ animationDelay: "0.25s", animationDuration: "0.42s" }}
            />
          </svg>
        </OutcomeBadge>
        <div className="flex flex-col gap-1">
          <h3 className="text-xl leading-7 font-extrabold text-foreground">Đã gửi cho điều dưỡng</h3>
          <p className="text-sm leading-6 text-muted-foreground">
            Tiếp tục theo kế hoạch của bạn. Nếu thấy dấu hiệu nguy hiểm, gọi 115.
          </p>
        </div>
      </div>
      <button
        type="button"
        onClick={onAgain}
        className="min-h-12 rounded-2xl border border-border bg-card px-4 text-base font-bold text-foreground transition duration-[180ms] hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand active:scale-[0.97] motion-reduce:active:scale-100"
      >
        Cập nhật lần nữa
      </button>
    </section>
  );
}

export interface FollowUpCheckInProps {
  sessionId: string;
  /** Hồ sơ của ca, để "sàng lọc lại" mở đúng người. */
  profileId: string | null;
  /** Lựa chọn chọn sẵn khi đi từ lời nhắc ở màn "Hôm nay" (`?checkin=`). */
  initialStatus?: string | null;
  className?: string;
}

/**
 * "Theo dõi sau kết quả": sau khi điều dưỡng chốt, người bệnh cho biết mình
 * thấy thế nào trong 14 ngày. Ghi chú đi qua bộ sàng lọc cấp cứu ở máy chủ;
 * máy chủ trả về việc nên làm (gọi 115, sàng lọc lại, hoặc tiếp tục kế hoạch)
 * và khối chuyển sang cảnh tương ứng. Một lượt không đổi mức ưu tiên đã chốt.
 */
export function FollowUpCheckIn({ sessionId, profileId, initialStatus = null, className }: FollowUpCheckInProps) {
  const listQuery = useSimpleFollowUps(sessionId);
  const submit = useSubmitSimpleFollowUp(sessionId);
  const now = useMinuteClock();
  const [outcome, setOutcome] = useState<SimpleFollowUpOutcomeDTO | null>(null);
  const [takeover, setTakeover] = useState(false);
  const dismissTakeover = useCallback(() => setTakeover(false), []);
  // Giữ nguyên khóa khi gửi lại sau lỗi, để máy chủ không ghi hai lần.
  const pendingKey = useRef<string | null>(null);

  const form = useForm<FollowUpFormValues>({
    resolver: zodResolver(followUpFormSchema),
    defaultValues: {
      status: isFollowUpStatus(initialStatus) ? initialStatus : "SAME",
      care_setting: null,
      note: "",
    },
  });
  const status = useWatch({ control: form.control, name: "status" });
  const note = useWatch({ control: form.control, name: "note" });

  const submitValues = async (values: FollowUpFormValues) => {
    pendingKey.current ??= crypto.randomUUID();
    try {
      const result = await submit.mutateAsync({
        status: values.status,
        care_setting: values.status === "SOUGHT_CARE" ? values.care_setting : null,
        note: values.note.trim() || null,
        client_message_id: pendingKey.current,
      });
      pendingKey.current = null;
      setOutcome(result);
      setTakeover(result.next_step === "EMERGENCY");
      form.reset({ status: values.status, care_setting: null, note: "" });
    } catch {
      // Lỗi hiện ngay dưới nút gửi; khóa được giữ để lần gửi lại không tạo bản trùng.
    }
  };

  // Đi từ lời nhắc ở màn "Hôm nay" (…#theo-doi): khối này dựng sau khi ca tải
  // xong, nên trình duyệt chưa kịp cuộn tới; cuộn một lần khi xuất hiện.
  const sectionRef = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (window.location.hash === `#${FOLLOW_UP_ANCHOR}`) {
      sectionRef.current?.scrollIntoView({ block: "start" });
    }
  }, []);

  const data = listQuery.data;
  const history = data?.follow_ups ?? [];
  const closesAt = parseDate(data?.closes_at);
  const slots = closesAt && now ? followUpStrip(history, closesAt, data?.window_days ?? 14, now) : [];
  const today = slots.findIndex((slot) => slot.today);
  const freshId = outcome?.follow_up.id ?? null;

  return (
    <section
      ref={sectionRef}
      id={FOLLOW_UP_ANCHOR}
      aria-labelledby="follow-up-title"
      className={cn("flex scroll-mt-24 flex-col gap-4 rounded-3xl border border-border bg-card p-4 sm:p-6", className)}
    >
      <header className="care-rise relative flex flex-col gap-3 overflow-hidden rounded-2xl bg-teal-900 px-4 pt-4 text-white dark:bg-teal-950">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <span className="text-xs font-extrabold tracking-wider text-teal-200 uppercase">Sau kết quả</span>
          {today >= 0 && (
            <span className="rounded-full bg-white/10 px-3 py-0.5 text-sm font-bold text-teal-100">
              Ngày {today + 1}/{slots.length}
            </span>
          )}
        </div>
        {/* Màu chữ đặt thẳng trên thẻ: lớp nền tô mọi h2 màu slate, đè cả chữ trắng kế thừa. */}
        <h2 id="follow-up-title" className="text-xl leading-7 font-extrabold tracking-tight text-white">
          Theo dõi sau kết quả
        </h2>
        <p className="text-sm leading-6 text-teal-100">
          {data && !data.open
            ? "Ca này đã hết thời gian theo dõi. Nếu có triệu chứng mới, hãy bắt đầu một lần sàng lọc mới."
            : `Cho điều dưỡng biết bạn thấy thế nào. Mở trong ${data?.window_days ?? 14} ngày sau khi có kết quả${
                closesAt ? `, đến ${formatDateTime(closesAt)}` : ""
              }.`}
        </p>
        {slots.length > 0 && <FollowUpStripBar slots={slots} tone="dark" />}
        <HeartTrace status={data?.open && !outcome ? status : null} className="-mx-4 h-14 w-[calc(100%+2rem)]" />
      </header>

      {listQuery.isLoading ? (
        <div aria-busy="true" aria-label="Đang tải phần theo dõi" className="skeleton-sweep relative h-40 overflow-hidden rounded-2xl bg-muted" />
      ) : listQuery.isError ? (
        <p role="status" className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-950 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100">
          Chưa tải được phần theo dõi.{" "}
          <button type="button" onClick={() => void listQuery.refetch()} className="min-h-11 font-bold underline underline-offset-4">
            Thử lại
          </button>
        </p>
      ) : outcome ? (
        <OutcomeScene
          key={outcome.follow_up.id}
          outcome={outcome}
          profileId={profileId}
          onAgain={() => {
            setOutcome(null);
            setTakeover(false);
          }}
        />
      ) : (
        data?.open && (
          <form
            onSubmit={(event) => void form.handleSubmit(submitValues)(event)}
            className="flex flex-col gap-4"
            noValidate
          >
            <fieldset className="flex flex-col gap-2">
              <legend className="mb-2 text-base font-bold text-foreground">Bạn thấy thế nào kể từ lúc khai báo?</legend>
              <Controller
                control={form.control}
                name="status"
                render={({ field }) => (
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {FOLLOW_UP_STATUSES.map((value, index) => {
                      const on = field.value === value;
                      const tone = FOLLOW_UP_TONE[value];
                      const hintId = `follow-up-hint-${sessionId}-${value}`;
                      return (
                        <label
                          key={value}
                          className="care-rise relative"
                          style={{ animationDelay: `${0.1 + index * 0.05}s` }}
                        >
                          <input
                            type="radio"
                            name={field.name}
                            value={value}
                            checked={on}
                            aria-label={FOLLOW_UP_STATUS_LABEL[value]}
                            aria-describedby={hintId}
                            onChange={() => {
                              field.onChange(value);
                              // Nơi khám chỉ có nghĩa với "Đã đi khám".
                              if (value !== "SOUGHT_CARE") form.setValue("care_setting", null);
                            }}
                            className="peer sr-only"
                          />
                          <span
                            className={cn(
                              "flex min-h-[72px] cursor-pointer flex-col justify-center gap-0.5 rounded-2xl border-2 px-3 py-2 transition duration-[180ms] peer-focus-visible:ring-2 peer-focus-visible:ring-brand peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-card active:scale-[0.97] motion-reduce:active:scale-100",
                              on ? tone.selected : "border-border bg-card text-foreground hover:-translate-y-0.5 hover:bg-muted/60 motion-reduce:hover:translate-y-0",
                            )}
                          >
                            <span className="text-base leading-6 font-bold">{FOLLOW_UP_STATUS_LABEL[value]}</span>
                            <span id={hintId} className="text-xs leading-4 font-semibold opacity-80">
                              {tone.hint}
                            </span>
                          </span>
                          {/* Dấu chọn treo ở góc, ngoài vùng chữ: ô hẹp bốn cột không bị đè lên tên lựa chọn. */}
                          {on && (
                            <span
                              aria-hidden="true"
                              className={cn(
                                "care-pop absolute -top-2 -right-2 flex size-[22px] items-center justify-center rounded-full text-white ring-2 ring-card",
                                tone.badge,
                              )}
                            >
                              <Check className="size-3" strokeWidth={4} />
                            </span>
                          )}
                        </label>
                      );
                    })}
                  </div>
                )}
              />
            </fieldset>

            <AnimatePresence initial={false}>
              {status === "SOUGHT_CARE" && (
                <motion.fieldset
                  key="care-setting"
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: "auto" }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: DURATION.base, ease: EASE_OUT }}
                  className="flex flex-col gap-2 overflow-hidden"
                >
                  <legend className="mb-2 text-sm font-bold text-foreground">Bạn đã khám ở đâu? (không bắt buộc)</legend>
                  <Controller
                    control={form.control}
                    name="care_setting"
                    render={({ field }) => (
                      <div className="flex flex-wrap gap-2">
                        {CARE_SETTINGS.map((value) => (
                          <label key={value} className="relative">
                            <input
                              type="radio"
                              name={field.name}
                              value={value}
                              checked={field.value === value}
                              onChange={() => field.onChange(value)}
                              className="peer sr-only"
                            />
                            <span
                              className={cn(
                                "flex min-h-11 cursor-pointer items-center rounded-full border px-4 text-sm font-bold transition duration-[180ms] peer-focus-visible:ring-2 peer-focus-visible:ring-brand active:scale-[0.97] motion-reduce:active:scale-100",
                                field.value === value
                                  ? "border-sky-600 bg-sky-600 text-white"
                                  : "border-sky-300 bg-card text-sky-900 hover:bg-sky-50 dark:border-sky-800 dark:text-sky-100 dark:hover:bg-sky-950/40",
                              )}
                            >
                              {CARE_SETTING_LABEL[value]}
                            </span>
                          </label>
                        ))}
                      </div>
                    )}
                  />
                </motion.fieldset>
              )}
            </AnimatePresence>

            <div className="care-rise flex flex-col gap-2" style={{ animationDelay: "0.3s" }}>
              <label htmlFor={`follow-up-note-${sessionId}`} className="text-sm font-bold text-foreground">
                Ghi chú thêm (không bắt buộc)
              </label>
              <textarea
                id={`follow-up-note-${sessionId}`}
                rows={3}
                maxLength={FOLLOW_UP_NOTE_MAX}
                placeholder="Ví dụ: hết sốt từ chiều qua, còn ho nhẹ"
                aria-describedby={`follow-up-note-hint-${sessionId}`}
                className="resize-none rounded-2xl border border-input bg-background px-4 py-3 text-base leading-6 text-foreground transition-shadow duration-[180ms] placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                {...form.register("note")}
              />
              <p id={`follow-up-note-hint-${sessionId}`} className="flex justify-between gap-4 text-sm text-muted-foreground">
                <span>Điều dưỡng đọc được ghi chú này.</span>
                <span aria-hidden="true">
                  {note.length}/{FOLLOW_UP_NOTE_MAX}
                </span>
              </p>
              {form.formState.errors.note && (
                <p className="text-sm font-semibold text-rose-700 dark:text-rose-300">{form.formState.errors.note.message}</p>
              )}
            </div>

            <button
              type="submit"
              disabled={submit.isPending}
              className="care-rise inline-flex min-h-12 items-center justify-center gap-2 rounded-2xl bg-brand px-6 text-base font-extrabold text-brand-foreground transition duration-[180ms] hover:bg-brand-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-2 focus-visible:ring-offset-background active:scale-[0.97] disabled:opacity-80 motion-reduce:active:scale-100 sm:self-start"
              style={{ animationDelay: "0.35s" }}
            >
              {submit.isPending ? (
                <>
                  <PulseGlyph className="h-5 w-8" />
                  Đang gửi…
                </>
              ) : (
                "Gửi cập nhật"
              )}
            </button>
            {submit.isError && (
              <p role="alert" className="text-sm font-semibold text-rose-700 dark:text-rose-300">
                {submit.error instanceof Error ? submit.error.message : "Chưa gửi được cập nhật. Vui lòng thử lại."}
              </p>
            )}
          </form>
        )
      )}

      {history.length > 0 && (
        <div className="flex flex-col gap-2">
          <h3 className="text-base font-bold text-foreground">Các lần trước</h3>
          <ul className="flex flex-col gap-2">
            <AnimatePresence initial={false}>
              {history.slice(0, 6).map((item) => {
                const at = parseDate(item.created_at);
                const fresh = item.id === freshId;
                return (
                  <motion.li
                    key={item.id}
                    layout="position"
                    initial={{ opacity: 0, y: -12 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: DURATION.gentle, ease: EASE_OUT }}
                    className={cn(
                      "flex flex-col gap-1 rounded-2xl border px-4 py-2",
                      item.flagged
                        ? "border-rose-300 bg-rose-50 dark:border-rose-800 dark:bg-rose-950/40"
                        : fresh
                          ? "border-brand-edge bg-brand-soft"
                          : "border-border bg-background",
                    )}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                      <span className="flex items-center gap-2 font-bold text-foreground">
                        <span
                          aria-hidden="true"
                          className={cn("size-2.5 rounded-full", item.flagged ? "bg-rose-500" : FOLLOW_UP_TONE[item.status].dot)}
                        />
                        {followUpLabel(item.status, item.care_setting)}
                        {fresh && (
                          <span className="care-pop rounded-full bg-brand px-2 py-0.5 text-xs font-extrabold text-brand-foreground">
                            Vừa gửi
                          </span>
                        )}
                      </span>
                      {at && <span className="text-muted-foreground">{formatDateTime(at)}</span>}
                    </div>
                    {item.note && <p className="text-sm leading-6 text-muted-foreground">{item.note}</p>}
                    {item.flagged && (
                      <p className="text-sm font-semibold text-rose-700 dark:text-rose-300">
                        Có dấu hiệu cần chú ý: {item.safety_label}
                      </p>
                    )}
                  </motion.li>
                );
              })}
            </AnimatePresence>
          </ul>
        </div>
      )}

      {takeover && outcome?.next_step === "EMERGENCY" && (
        <EmergencyTakeover
          message={outcome.safety_message}
          retriage={retriageHref(outcome.follow_up.note, profileId)}
          onDismiss={dismissTakeover}
        />
      )}
    </section>
  );
}
