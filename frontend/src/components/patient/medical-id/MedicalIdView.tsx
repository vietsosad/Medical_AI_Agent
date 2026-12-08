"use client";

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { motion } from "framer-motion";
import { Maximize2, PencilLine, Phone, Printer, TriangleAlert, X } from "lucide-react";

import { useActiveProfile } from "@/components/patient/shell/use-active-profile";
import { useEhrLite, useEmergencyContacts } from "@/hooks/queries/use-clinical-profile";
import { buildMedicalId, type MedicalIdView as MedicalIdModel } from "@/lib/medical-id";
import { DURATION, EASE_OUT } from "@/lib/motion";
import { cn } from "@/lib/utils";

function subscribeNothing(): () => void {
  return () => undefined;
}

/** Đầu ngày hôm nay theo giờ máy người dùng: giữ nguyên giữa các lần dựng trong ngày. */
function startOfToday(): number {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
}

/** Ngày hôm nay ở trình duyệt; máy chủ không dựng thẻ nên mốc 0 không bao giờ hiện ra. */
function useToday(): Date | null {
  const today = useSyncExternalStore(subscribeNothing, startOfToday, () => 0);
  return useMemo(() => (today === 0 ? null : new Date(today)), [today]);
}

function delay(seconds: number): React.CSSProperties {
  return { animationDelay: `${seconds}s` };
}

function Field({
  title,
  tone = "neutral",
  at,
  children,
}: {
  title: string;
  tone?: "danger" | "neutral";
  at: number;
  children: React.ReactNode;
}) {
  return (
    <div className="care-rise flex flex-col gap-2" style={delay(at)}>
      <h2
        className={cn(
          "text-sm font-extrabold tracking-wide uppercase",
          tone === "danger" ? "text-rose-800 dark:text-rose-200" : "text-slate-700 dark:text-slate-300",
        )}
      >
        {title}
      </h2>
      {children}
    </div>
  );
}

function Empty() {
  return <p className="text-base leading-6 text-muted-foreground">Chưa khai báo</p>;
}

/**
 * Nhịp tim chạy sát mép dưới nền đỏ của thẻ. Chỉ trang trí, nên thấp vừa đủ
 * để không cắt ngang dòng tuổi và ngày sinh mà nhân viên y tế cần đọc.
 */
function HeaderTrace() {
  return (
    <svg
      viewBox="0 0 420 60"
      preserveAspectRatio="none"
      fill="none"
      aria-hidden="true"
      className="pointer-events-none absolute inset-x-0 -bottom-1.5 h-9 w-full opacity-35 print:hidden"
    >
      <path
        d="M0 40 H60 L72 14 L84 56 L94 30 L102 40 H200 L212 14 L224 56 L234 30 L242 40 H340 L352 14 L364 56 L374 30 L382 40 H420"
        pathLength={100}
        stroke="#ffffff"
        strokeWidth={3}
        strokeLinecap="round"
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
        className="care-trace"
        style={{ animationDuration: "4s" }}
      />
    </svg>
  );
}

function MedicalIdCardBody({ view }: { view: MedicalIdModel }) {
  return (
    <article
      aria-labelledby="medical-id-name"
      className="overflow-hidden rounded-3xl border-2 border-rose-300 bg-card shadow-[0_12px_24px_rgb(159_18_57/0.10)] print:border-black print:shadow-none dark:border-rose-800"
    >
      <header className="relative flex items-center justify-between gap-4 overflow-hidden bg-rose-600 p-4 text-white sm:p-6 print:bg-white print:text-black">
        <HeaderTrace />
        <div className="relative flex min-w-0 flex-col gap-1">
          <span className="text-sm font-semibold tracking-wide uppercase">Thông tin y tế khẩn cấp</span>
          {/* Màu đặt thẳng trên thẻ: lớp nền tô mọi h1 màu slate, đè cả chữ trắng kế thừa. */}
          <h1 id="medical-id-name" className="text-2xl leading-8 font-extrabold tracking-tight text-white print:text-black">
            {view.name}
          </h1>
          {view.identityLine && <p className="text-base leading-6">{view.identityLine}</p>}
        </div>
        <div className="care-flip relative flex size-20 shrink-0 flex-col items-center justify-center rounded-2xl bg-white text-rose-700 print:border print:border-black print:text-black">
          <span className="text-sm font-bold">Nhóm máu</span>
          <span className="text-2xl leading-8 font-extrabold">{view.bloodType ?? "?"}</span>
        </div>
      </header>

      <div className="flex flex-col gap-5 p-4 sm:p-6">
        <Field title="Dị ứng" tone="danger" at={0.35}>
          {view.allergies.length ? (
            <ul className="flex flex-wrap gap-2">
              {view.allergies.map((allergy, index) => (
                <li
                  key={allergy.key}
                  className={cn(
                    "care-pop flex items-center gap-2 rounded-full border px-4 py-1 text-base text-rose-950 dark:text-rose-100",
                    allergy.severe
                      ? "border-rose-300 bg-rose-50 font-extrabold dark:border-rose-800 dark:bg-rose-950/40"
                      : "border-rose-200 bg-card font-semibold dark:border-rose-900",
                  )}
                  style={delay(0.4 + Math.min(index, 6) * 0.06)}
                >
                  {allergy.severe && (
                    <span aria-hidden="true" className="relative size-2 shrink-0 print:hidden">
                      <span className="care-ripple bg-rose-500" />
                      <span className="absolute inset-0 rounded-full bg-rose-600" />
                    </span>
                  )}
                  {allergy.name}
                  {allergy.severe && <span className="sr-only"> (nặng)</span>}
                </li>
              ))}
            </ul>
          ) : (
            <Empty />
          )}
        </Field>

        <Field title="Bệnh nền" at={0.5}>
          {view.conditions.length ? (
            <p className="text-base leading-6 text-foreground">{view.conditions.join(" · ")}</p>
          ) : (
            <Empty />
          )}
        </Field>

        <Field title="Thuốc đang dùng" at={0.55}>
          {view.medications.length ? (
            <ul className="flex flex-col gap-1 text-base leading-6 text-foreground">
              {view.medications.map((medication) => (
                <li key={medication}>{medication}</li>
              ))}
            </ul>
          ) : (
            <Empty />
          )}
        </Field>

        {(view.heightCm || view.weightKg) && (
          <p className="care-rise flex flex-wrap gap-6 text-base" style={delay(0.58)}>
            {view.heightCm ? (
              <span>
                <span className="text-muted-foreground">Chiều cao </span>
                <strong>{view.heightCm} cm</strong>
              </span>
            ) : null}
            {view.weightKg ? (
              <span>
                <span className="text-muted-foreground">Cân nặng </span>
                <strong>{view.weightKg} kg</strong>
              </span>
            ) : null}
          </p>
        )}

        <div className="border-t border-border pt-5">
          <Field title="Người liên hệ khẩn cấp" at={0.6}>
            {view.contacts.length ? (
              <ul className="flex flex-col gap-2">
                {view.contacts.map((contact) => (
                  <li key={contact.key}>
                    {/* Gọi người thân, không phải 115: được phép ở mọi màn. */}
                    <a
                      href={`tel:${contact.dial}`}
                      className={cn(
                        "flex min-h-14 items-center justify-between gap-4 rounded-2xl border px-4 py-2 transition duration-[180ms] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand active:scale-[0.98] motion-reduce:active:scale-100",
                        contact.primary
                          ? "border-brand-edge bg-brand-soft text-brand-ink hover:bg-brand-soft/70"
                          : "border-border bg-card text-foreground hover:bg-muted",
                      )}
                    >
                      <span className="flex min-w-0 flex-col">
                        <strong className="text-base">{contact.name}</strong>
                        <span className="text-sm">
                          {contact.relation} · {contact.phone}
                        </span>
                      </span>
                      <span
                        aria-hidden="true"
                        className={cn(
                          "flex size-10 shrink-0 items-center justify-center rounded-full print:hidden",
                          contact.primary ? "bg-brand text-brand-foreground" : "bg-muted text-brand",
                        )}
                      >
                        <Phone className="size-[18px]" />
                      </span>
                      <span className="sr-only">Gọi {contact.name}</span>
                    </a>
                  </li>
                ))}
              </ul>
            ) : (
              <Empty />
            )}
          </Field>
        </div>

        <p className="text-sm text-muted-foreground">
          {view.updatedAt
            ? `Cập nhật ${view.updatedAt.toLocaleDateString("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" })} · `
            : ""}
          Do người bệnh tự khai, chưa được nhân viên y tế xác minh.
        </p>
      </div>
    </article>
  );
}

interface WakeLockHandle {
  release: () => Promise<void>;
}

/** Giữ màn hình sáng khi trình duyệt cho phép; không được thì thôi, không báo lỗi. */
function useScreenAwake(active: boolean): boolean {
  const [awake, setAwake] = useState(false);
  useEffect(() => {
    if (!active) return;
    const wakeLock = (navigator as Navigator & { wakeLock?: { request: (type: "screen") => Promise<WakeLockHandle> } })
      .wakeLock;
    if (!wakeLock) return;
    let handle: WakeLockHandle | null = null;
    let cancelled = false;
    wakeLock
      .request("screen")
      .then((lock) => {
        if (cancelled) {
          void lock.release();
          return;
        }
        handle = lock;
        setAwake(true);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
      setAwake(false);
      void handle?.release().catch(() => undefined);
    };
  }, [active]);
  return awake;
}

/**
 * "Đưa cho nhân viên y tế": thẻ phóng ra phủ kín màn hình, nền trắng chữ thật
 * to, dị ứng đóng khung đỏ. Giữ màn hình sáng nếu trình duyệt cho phép. Esc
 * hoặc nút đóng để quay lại.
 */
function HandoffMode({ view, onClose }: { view: MedicalIdModel; onClose: () => void }) {
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const awake = useScreenAwake(true);
  const primary = view.contacts[0];

  useEffect(() => {
    closeRef.current?.focus();
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = previous;
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  return createPortal(
    <section
      role="dialog"
      aria-modal="true"
      aria-labelledby="handoff-name"
      className="care-zoom fixed inset-0 z-[70] flex flex-col overflow-y-auto bg-white text-slate-950 print:hidden"
    >
      <div className="sticky top-0 flex items-center justify-between gap-2 bg-slate-950 py-2 pr-2 pl-4 text-white">
        <span className="flex items-center gap-2 text-sm font-bold">
          <span aria-hidden="true" className={cn("size-2 rounded-full", awake ? "bg-emerald-400" : "bg-slate-500")} />
          {awake ? "Màn hình đang giữ sáng" : "Chạm nhẹ để màn hình không tắt"}
        </span>
        <button
          ref={closeRef}
          type="button"
          onClick={onClose}
          aria-label="Thoát chế độ cho nhân viên y tế"
          className="flex size-11 items-center justify-center rounded-xl bg-white/10 text-white transition-colors duration-[180ms] hover:bg-white/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white"
        >
          <X className="size-5" aria-hidden="true" />
        </button>
      </div>
      <div className="mx-auto flex w-full max-w-xl flex-1 flex-col gap-5 px-5 py-6">
        <div className="care-rise flex items-start justify-between gap-4" style={delay(0.15)}>
          <div className="flex min-w-0 flex-col">
            <span className="text-sm font-extrabold tracking-wider text-rose-700 uppercase">Thông tin cấp cứu</span>
            {/* Màn này luôn nền trắng, kể cả khi máy đang ở chế độ tối. */}
            <h2 id="handoff-name" className="text-3xl leading-10 font-extrabold text-slate-950">
              {view.name}
            </h2>
            {view.identityLine && <span className="text-lg text-slate-700">{view.identityLine}</span>}
          </div>
          <div className="flex size-24 shrink-0 flex-col items-center justify-center rounded-[20px] bg-rose-700 text-white">
            <span className="text-sm font-bold">Nhóm máu</span>
            <span className="text-4xl leading-[44px] font-extrabold">{view.bloodType ?? "?"}</span>
          </div>
        </div>

        <div className="care-rise rounded-[20px] border-[3px] border-rose-600 bg-rose-50 p-4" style={delay(0.22)}>
          <h3 className="text-lg font-extrabold text-rose-800 uppercase">Dị ứng</h3>
          {view.allergies.length ? (
            <ul className="mt-1 flex flex-col">
              {view.allergies.map((allergy) => (
                <li key={allergy.key} className="text-2xl leading-9 font-extrabold text-rose-900">
                  {allergy.name}
                  {allergy.severe ? " (nặng)" : ""}
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-xl font-bold text-slate-700">Chưa khai báo</p>
          )}
        </div>

        <div className="care-rise flex flex-col gap-1" style={delay(0.28)}>
          <h3 className="text-base font-extrabold text-slate-700 uppercase">Bệnh nền</h3>
          <p className="text-xl leading-8 font-bold">{view.conditions.length ? view.conditions.join(" · ") : "Chưa khai báo"}</p>
        </div>

        <div className="care-rise flex flex-col gap-1" style={delay(0.34)}>
          <h3 className="text-base font-extrabold text-slate-700 uppercase">Thuốc đang dùng</h3>
          <p className="text-xl leading-8 font-bold">
            {view.medications.length ? view.medications.join(" · ") : "Chưa khai báo"}
          </p>
        </div>

        {primary && (
          <a
            href={`tel:${primary.dial}`}
            className="care-rise mt-auto flex min-h-16 items-center justify-between gap-4 rounded-[18px] bg-teal-700 px-4 py-2 text-white transition duration-[180ms] hover:bg-teal-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2 active:scale-[0.98] motion-reduce:active:scale-100"
            style={delay(0.4)}
          >
            <span className="flex min-w-0 flex-col">
              <strong className="text-lg">Gọi {primary.name}</strong>
              <span className="text-sm text-teal-50">
                {primary.relation} · {primary.phone}
              </span>
            </span>
            <Phone className="size-6 shrink-0" aria-hidden="true" />
          </a>
        )}
      </div>
    </section>,
    document.body,
  );
}

/**
 * Thẻ y tế khẩn cấp của hồ sơ đang xem: thứ nhân viên cấp cứu cần biết trong
 * phút đầu (dị ứng, bệnh nền, thuốc, nhóm máu, người thân), đọc được trên màn
 * hình, phóng to cho nhân viên y tế, hoặc in ra giấy. Mọi dữ liệu là người
 * bệnh tự khai.
 */
export function MedicalIdView() {
  const { active, isLoading: profileLoading, isError: profileError } = useActiveProfile();
  const ehrQuery = useEhrLite(active?.id ?? null);
  const contactsQuery = useEmergencyContacts(active?.id ?? null);
  const today = useToday();
  const [handoff, setHandoff] = useState(false);
  const closeHandoff = useCallback(() => setHandoff(false), []);

  const view = useMemo(
    () => (active && today ? buildMedicalId(active, ehrQuery.data, contactsQuery.data, today) : null),
    [active, ehrQuery.data, contactsQuery.data, today],
  );
  const loading = profileLoading || (Boolean(active) && (ehrQuery.isLoading || contactsQuery.isLoading)) || !today;

  return (
    <div className="mx-auto flex w-full max-w-2xl flex-col gap-6 pb-8">
      <header className="care-rise flex flex-col gap-1 print:hidden">
        <p className="text-sm font-semibold text-brand">Hồ sơ sức khỏe</p>
        <p className="text-2xl font-extrabold tracking-tight text-foreground">Thẻ y tế khẩn cấp</p>
        <p className="text-base leading-6 text-muted-foreground">
          Khi cấp cứu, đưa màn hình này cho nhân viên y tế. Thông tin lấy từ hồ sơ bạn đã khai.
        </p>
      </header>

      {loading ? (
        <div aria-busy="true" aria-label="Đang tải thẻ y tế" className="skeleton-sweep relative h-[32rem] overflow-hidden rounded-3xl bg-muted" />
      ) : profileError || !view ? (
        <p role="status" className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-base leading-6 text-amber-950 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100">
          Chưa tải được hồ sơ để dựng thẻ. Hãy thử tải lại trang, hoặc{" "}
          <Link href="/profile" className="font-bold underline underline-offset-4">
            tạo hồ sơ sức khỏe
          </Link>{" "}
          trước.
        </p>
      ) : (
        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: DURATION.gentle, ease: EASE_OUT }}
          className="flex flex-col gap-4"
        >
          {(ehrQuery.isError || contactsQuery.isError) && (
            <p role="status" className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-950 print:hidden dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100">
              Một phần hồ sơ chưa tải được, thẻ đang hiện những gì đã có.
            </p>
          )}

          <MedicalIdCardBody view={view} />

          <button
            type="button"
            onClick={() => setHandoff(true)}
            className="care-rise inline-flex min-h-14 items-center justify-center gap-2 rounded-2xl bg-slate-950 px-6 text-base font-extrabold text-white transition duration-[180ms] hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-2 focus-visible:ring-offset-background active:scale-[0.97] print:hidden motion-reduce:active:scale-100 dark:bg-white dark:text-slate-950 dark:hover:bg-slate-200"
            style={delay(0.7)}
          >
            <Maximize2 className="size-5" aria-hidden="true" />
            Đưa cho nhân viên y tế
          </button>

          <div className="care-rise grid grid-cols-2 gap-2 print:hidden" style={delay(0.75)}>
            <button
              type="button"
              onClick={() => window.print()}
              className="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl border border-border bg-card px-4 text-base font-bold text-foreground transition duration-[180ms] hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand active:scale-[0.97] motion-reduce:active:scale-100"
            >
              <Printer className="size-4" aria-hidden="true" />
              In thẻ
            </button>
            <Link
              href="/profile/ehr"
              className="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl border border-brand-edge bg-brand-soft px-4 text-base font-bold text-brand-ink transition duration-[180ms] hover:bg-brand-soft/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand active:scale-[0.97] motion-reduce:active:scale-100"
            >
              <PencilLine className="size-4" aria-hidden="true" />
              Sửa hồ sơ
            </Link>
          </div>

          {view.missing.length > 0 && (
            <p className="flex items-start gap-2 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm leading-6 text-amber-950 print:hidden dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100">
              <TriangleAlert className="mt-0.5 size-5 shrink-0" aria-hidden="true" />
              <span>
                <strong className="font-bold">Còn thiếu:</strong> {view.missing.join(", ")}. Thẻ càng đủ, nhân viên cấp
                cứu càng ít phải hỏi lại.
              </span>
            </p>
          )}

        </motion.div>
      )}

      {/* Ngoài khối động: phần tử cha có transform sẽ giam `position: fixed`. */}
      {handoff && view && <HandoffMode view={view} onClose={closeHandoff} />}
    </div>
  );
}
