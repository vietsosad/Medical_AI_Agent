"use client";

import { Fragment, useId, useState, type CSSProperties } from "react";
import { ArrowDown, Check, LoaderCircle, ShieldAlert, Sparkles } from "lucide-react";

import { esiTheme } from "@/components/clinical/nurse-simple/esi-theme";
import { cn } from "@/lib/utils";

import {
  SIDE_ACCENT,
  WELCOME_COPY,
  accentSideForWelcome,
  type LoginSide,
  type WelcomeKind,
} from "./login-roles";

/*
 * SÂN KHẤU "HAI PHÍA CỦA MỘT CA"
 *
 * Một dải rộng hơn khung nhìn chứa cả hai phía: người bệnh (sáng, lục lam) và
 * điều dưỡng (Deep Slate Night ER). Khung chỉ thấy một phía cùng một mép hé
 * của phía kia; đổi vai thì cả dải lia ngang, còn tin nhắn của người bệnh bay
 * theo đường chéo và hoá thành thẻ "Cần xem ngay" trong hàng đợi -- đúng hành
 * trình thật của một ca.
 *
 * Bề rộng dải k = 176% khung khi xếp chồng (dưới xl), 186% từ xl. Mỗi nửa
 * rộng k/2 = 88% / 93% khung, nên phía bên kia luôn hé ra 12% / 7%. Lia sang
 * phía nhân viên = dịch -(k - 1)/k bề rộng dải: 43.182% / 46.237%.
 *
 * Mọi chi tiết trong cảnh được neo từ ĐÁY: khung thấp đi thì chỉ khoảng trống
 * giữa tiêu đề và cảnh co lại, không có gì đè lên nhau. Toàn bộ cảnh là minh
 * hoạ (`aria-hidden`); nửa đang khuất cũng `aria-hidden`.
 */

const PAN_EASE = "ease-[cubic-bezier(0.76,0,0.24,1)]";

const PAN: Record<LoginSide, { rest: string; peek: string }> = {
  patient: {
    rest: "translate-x-0",
    peek: "-translate-x-[4%] xl:-translate-x-[2.4%]",
  },
  staff: {
    rest: "-translate-x-[43.182%] xl:-translate-x-[46.237%]",
    peek: "-translate-x-[39.182%] xl:-translate-x-[43.837%]",
  },
};

/** Phía người bệnh: căn phải trong nửa sáng. Phía nhân viên: đầu hàng đợi. */
const BATON_POSITION: Record<LoginSide, string> = {
  patient: "bottom-22 left-[calc(88%-16px)] -translate-x-full xl:bottom-52 xl:left-[calc(93%-56px)]",
  staff: "bottom-28 left-[calc(12%+24px)] translate-x-0 xl:bottom-72 xl:left-[calc(7%+72px)]",
};

const ECG_PATH =
  "M0 34 H90 L100 34 L108 18 L118 52 L128 6 L138 34 H215 L225 34 L233 24 L240 40 L248 34 H340 L348 18 L358 52 L368 6 L378 34 H470 L478 26 L486 40 L494 34 H560 L568 18 L578 52 L588 6 L598 34 H690 L698 26 L706 40 L714 34 H800 L808 18 L818 52 L828 6 L838 34 H930 L938 26 L946 40 L954 34 H1000";

interface QueueRow {
  id: string;
  esi: number;
  /** Chữ trên ô ESI, đủ tương phản với `esiTheme(esi).rail`. */
  ink: string;
  title: string;
  meta: string;
  /** Thanh thời gian chờ đã trôi. */
  waited: string;
  delayMs: number;
  /** Chỉ hiện khi khung đủ cao (từ xl). */
  wideOnly: boolean;
}

const QUEUE: readonly QueueRow[] = [
  { id: "fever", esi: 2, ink: "text-orange-950", title: "Sốt cao, li bì", meta: "4 tuổi · chờ 6 phút", waited: "28%", delayMs: 800, wideOnly: false },
  { id: "abdomen", esi: 3, ink: "text-amber-950", title: "Đau bụng âm ỉ", meta: "Người lớn · chờ 18 phút", waited: "54%", delayMs: 900, wideOnly: true },
  { id: "cough", esi: 4, ink: "text-emerald-950", title: "Ho, sổ mũi", meta: "Người lớn · chờ 32 phút", waited: "80%", delayMs: 1000, wideOnly: true },
];

type JourneyState = "done" | "current" | "next";

const JOURNEY: readonly { id: string; label: string; state: JourneyState }[] = [
  { id: "profile", label: "Hồ sơ", state: "done" },
  { id: "chat", label: "Trò chuyện", state: "current" },
  { id: "review", label: "Điều dưỡng xem", state: "next" },
  { id: "result", label: "Kết quả", state: "next" },
];

const delay = (ms: number): CSSProperties => ({ animationDelay: `${ms}ms` });

interface CareRelayStageProps {
  side: LoginSide;
  /** Đang lia: cả hai cảnh cùng có mặt, chip tiếp sức hiện trên tin nhắn. */
  switching: boolean;
  /** Bật chuyển cảnh. Tắt cho tới lần chọn đầu tiên, để `?role=staff` không lia lúc tải trang. */
  animate: boolean;
  /** Đã đăng nhập: phủ thẻ chào theo vai trò thật. */
  welcome: WelcomeKind | null;
  onSelectSide: (side: LoginSide) => void;
}

export function CareRelayStage({ side, switching, animate, welcome, onSelectSide }: CareRelayStageProps) {
  const [peek, setPeek] = useState(false);
  const gradientId = `login-ecg-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const isPatient = side === "patient";
  const showPatientScene = isPatient || switching;
  const showStaffScene = !isPatient || switching;
  const sliverActive = !switching && welcome === null;

  const select = (next: LoginSide) => {
    setPeek(false);
    onSelectSide(next);
  };

  const fade = animate && "transition-opacity duration-[450ms] delay-300 motion-reduce:transition-none";
  // Tiêu đề của nửa đang khuất ẩn hẳn (không lộ mảnh chữ qua mép hé) và hiện
  // dần khi camera lia tới.
  const headerFade = (active: boolean) =>
    cn(
      animate && "transition-opacity duration-500 motion-reduce:transition-none",
      active ? "opacity-100 delay-500" : "opacity-0 delay-0",
    );

  return (
    <section
      aria-label="Hai phía của một ca sàng lọc"
      className="relative h-88 overflow-hidden rounded-3xl bg-teal-50 xl:h-[clamp(616px,calc(100dvh-15rem),720px)] xl:rounded-[32px] dark:bg-teal-950"
    >
      {/* Dải sân khấu */}
      <div
        className={cn(
          "absolute inset-y-0 left-0 flex w-[176%] xl:w-[186%]",
          PAN[side][peek ? "peek" : "rest"],
          animate && `transition-[translate] duration-[1150ms] ${PAN_EASE} motion-reduce:transition-none`,
        )}
      >
        {/* ---------- Phía người bệnh ---------- */}
        <div aria-hidden={!isPatient || undefined} className="relative h-full w-1/2 shrink-0 overflow-hidden">
          <div aria-hidden="true" className="absolute -right-28 -top-28 size-70 xl:-right-38 xl:-top-38 xl:size-110">
            <span className="login-breathe absolute inset-0 rounded-full border-[1.5px] border-teal-200 dark:border-teal-800" />
            <span
              className="login-breathe absolute inset-11 rounded-full border-[1.5px] border-teal-300 xl:inset-15 dark:border-teal-700"
              style={delay(800)}
            />
            <span
              className="login-breathe absolute inset-22 rounded-full bg-teal-100 xl:inset-30 dark:bg-teal-900/60"
              style={delay(1600)}
            />
          </div>
          <span aria-hidden="true" className="login-float absolute right-[18%] top-[34%] hidden size-3 rounded-full bg-teal-400 xl:block" style={{ animationDuration: "5s" }} />
          <span aria-hidden="true" className="login-float absolute right-[34%] top-[17%] hidden size-2 rounded-full bg-sky-400 xl:block" style={{ animationDuration: "7s", ...delay(1000) }} />
          <span aria-hidden="true" className="login-float absolute right-[10%] top-[52%] hidden size-2 rounded-full bg-teal-300 xl:block" style={delay(500)} />

          <div className={cn("absolute inset-x-4 top-4 xl:inset-x-14 xl:top-14", headerFade(isPatient))}>
            <p className="inline-flex min-h-8 items-center rounded-full bg-teal-100 px-4 text-sm font-bold text-teal-800 dark:bg-teal-900 dark:text-teal-100">
              Phía người bệnh &amp; người nhà
            </p>
            <h2 className="mt-2 text-xl font-extrabold leading-tight tracking-tight text-teal-950 min-[432px]:text-2xl xl:mt-4 xl:text-4xl xl:leading-[1.08] min-[1400px]:text-5xl dark:text-teal-50">
              <span className="block">Kể bằng lời của bạn.</span>
              <span className="block text-teal-700 dark:text-teal-300">Điều dưỡng xem lại.</span>
            </h2>
            <p className="mt-4 hidden max-w-lg text-base leading-relaxed text-teal-900/80 xl:[@media(min-height:928px)]:block dark:text-teal-100/80">
              Trợ lý hỏi từng câu ngắn, rồi chuyển phiên tới điều dưỡng đang trực để chốt mức độ khẩn cấp.
            </p>
          </div>

          {showPatientScene ? (
            <div aria-hidden="true">
              <div
                className="login-rise absolute bottom-48 left-4 hidden items-end gap-2 min-[432px]:flex xl:bottom-84 xl:left-14"
                style={delay(500)}
              >
                <AssistantAvatar />
                <span className="rounded-[20px_20px_20px_6px] bg-white px-4 py-2 text-sm leading-6 text-slate-900 shadow-[0_10px_24px_-18px_rgb(15_23_42/0.5)] xl:py-4 xl:text-base dark:bg-slate-900 dark:text-slate-100">
                  <span className="xl:hidden">Hôm nay ai đang không khỏe?</span>
                  <span className="hidden xl:inline">Chào bạn, hôm nay ai đang không khỏe?</span>
                </span>
              </div>

              <div className="login-rise absolute bottom-10 left-4 flex items-end gap-2 xl:bottom-38 xl:left-14" style={delay(900)}>
                <AssistantAvatar />
                <span className="flex gap-2 rounded-[20px_20px_20px_6px] bg-white p-4 shadow-[0_10px_24px_-18px_rgb(15_23_42/0.5)] dark:bg-slate-900">
                  <span className="typing-dot size-2 rounded-full bg-teal-700 dark:bg-teal-300" />
                  <span className="typing-dot size-2 rounded-full bg-teal-700 dark:bg-teal-300" style={delay(150)} />
                  <span className="typing-dot size-2 rounded-full bg-teal-700 dark:bg-teal-300" style={delay(300)} />
                </span>
              </div>

              <div className="login-rise absolute inset-x-14 bottom-18 hidden items-start xl:flex" style={delay(1100)}>
                {JOURNEY.map((step, index) => (
                  <Fragment key={step.id}>
                    {index > 0 ? (
                      <span
                        className={cn(
                          "mt-4 h-0.5 flex-1",
                          step.state === "next" ? "bg-teal-200 dark:bg-teal-800" : "bg-teal-700 dark:bg-teal-400",
                        )}
                      />
                    ) : null}
                    <JourneyStep label={step.label} state={step.state} />
                  </Fragment>
                ))}
              </div>
            </div>
          ) : null}
        </div>

        {/* ---------- Phía điều dưỡng & bác sĩ ---------- */}
        <div
          aria-hidden={isPatient || undefined}
          className="relative h-full w-1/2 shrink-0 overflow-hidden bg-slate-950 [clip-path:polygon(20px_0,100%_0,100%_100%,0_100%)] xl:[clip-path:polygon(40px_0,100%_0,100%_100%,0_100%)]"
        >
          <div
            aria-hidden="true"
            className="absolute inset-0 bg-[radial-gradient(rgb(148_163_184/0.16)_1px,transparent_1px)] bg-size-[18px_18px] xl:bg-size-[22px_22px]"
          />
          <div aria-hidden="true" className="absolute -right-24 -top-24 size-64 xl:-right-32 xl:-top-32 xl:size-100">
            <span className="login-orbit absolute inset-0 rounded-full border-[1.5px] border-dashed border-sky-300/40" />
            <span className="login-breathe absolute inset-12 rounded-full border-[1.5px] border-sky-400/35 xl:inset-[70px]" style={{ animationDuration: "5s" }} />
            <span className="absolute inset-24 rounded-full bg-sky-400/10 xl:inset-[140px]" />
          </div>

          <div className={cn("absolute left-6 right-4 top-4 xl:left-18 xl:right-14 xl:top-14", headerFade(!isPatient))}>
            <div className="flex flex-wrap items-center gap-2">
              <p className="inline-flex min-h-8 items-center rounded-full bg-sky-400/15 px-4 text-sm font-bold text-sky-300">
                Phía điều dưỡng &amp; bác sĩ
              </p>
              <p className="hidden min-h-8 items-center gap-2 rounded-full bg-emerald-400/15 px-4 text-sm font-bold text-emerald-300 xl:inline-flex">
                <span aria-hidden="true" className="relative size-2 rounded-full bg-emerald-400">
                  <span className="login-ping absolute inset-0 rounded-full bg-emerald-400" />
                </span>
                Đang trực
              </p>
            </div>
            <h2 className="mt-2 text-xl font-extrabold leading-tight tracking-tight text-white min-[432px]:text-2xl xl:mt-4 xl:text-4xl xl:leading-[1.08] min-[1400px]:text-5xl">
              <span className="block">Ca khẩn lên đầu.</span>
              <span className="block text-sky-300">Quyết định có người ký.</span>
            </h2>
            <p className="mt-4 hidden max-w-lg text-base leading-relaxed text-slate-300 xl:[@media(min-height:928px)]:block">
              Hàng đợi xếp theo mức ưu tiên. Cờ cần xem ngay đến trước cả đề xuất của AI.
            </p>
          </div>

          {showStaffScene ? (
            <div aria-hidden="true">
              <div className="absolute bottom-10 left-6 right-4 flex flex-col gap-2 xl:bottom-18 xl:left-18 xl:right-auto xl:w-96">
                {QUEUE.map((row) => (
                  <QueueCard key={row.id} row={row} />
                ))}
              </div>

              <div
                className="login-rise absolute bottom-36 left-120 right-14 hidden flex-col gap-2 rounded-2xl border border-rose-800 bg-rose-950/80 p-4 min-[1440px]:flex"
                style={delay(1150)}
              >
                <span className="flex items-center gap-2 text-sm font-extrabold uppercase tracking-wide text-rose-300">
                  <ShieldAlert className="size-4 shrink-0" aria-hidden="true" />
                  Cần xem ngay · 08:15
                </span>
                <span className="text-sm leading-relaxed text-rose-100">
                  Sàng lọc tự động phát hiện đau ngực trong lời người bệnh. Đây không phải mức ESI.
                </span>
                <span className="inline-flex min-h-8 items-center gap-2 self-start rounded-xl border-[1.5px] border-rose-400 px-4 text-sm font-bold text-rose-50">
                  <Check className="size-4" strokeWidth={3} aria-hidden="true" />
                  Đã nhận cảnh báo
                </span>
                <span className="text-sm text-rose-300">Người bệnh thấy ngay: điều dưỡng đã nhận cảnh báo.</span>
              </div>
            </div>
          ) : null}
        </div>

        {/* Nhịp tim chạy suốt dải, lục lam sang lam trời ở giữa hai phía */}
        <svg
          aria-hidden="true"
          viewBox="0 0 1000 60"
          preserveAspectRatio="none"
          className="pointer-events-none absolute inset-x-0 bottom-1 h-7 w-full overflow-visible xl:bottom-2 xl:h-12"
        >
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stopColor="#14b8a6" />
              <stop offset="0.47" stopColor="#14b8a6" />
              <stop offset="0.53" stopColor="#38bdf8" />
              <stop offset="1" stopColor="#38bdf8" />
            </linearGradient>
          </defs>
          <path
            d={ECG_PATH}
            pathLength={1000}
            fill="none"
            stroke={`url(#${gradientId})`}
            strokeOpacity={0.3}
            strokeWidth={2}
            vectorEffect="non-scaling-stroke"
          />
          <path
            d={ECG_PATH}
            pathLength={1000}
            fill="none"
            stroke={`url(#${gradientId})`}
            strokeWidth={3}
            strokeLinecap="round"
            vectorEffect="non-scaling-stroke"
            className="login-comet drop-shadow-[0_0_6px_#5eead4]"
          />
        </svg>
      </div>

      {/* Mép hé: bấm để sang phía kia. Không nằm trong thứ tự Tab -- công tắc
          vai trò trong thẻ biểu mẫu là lối chính cho bàn phím. */}
      {sliverActive && isPatient ? (
        <button
          type="button"
          tabIndex={-1}
          aria-label="Chuyển sang đăng nhập cho nhân viên y tế"
          onClick={() => select("staff")}
          onMouseEnter={() => setPeek(true)}
          onMouseLeave={() => setPeek(false)}
          className="absolute inset-y-0 right-0 z-10 flex w-[12%] cursor-pointer items-center justify-center xl:w-[7%]"
        >
          <span className="inline-flex items-center gap-2 text-sm font-extrabold tracking-[0.12em] text-sky-200 [writing-mode:vertical-rl]">
            NHÂN VIÊN Y TẾ
            <ArrowDown className="size-4" strokeWidth={2.4} aria-hidden="true" />
          </span>
        </button>
      ) : null}
      {sliverActive && !isPatient ? (
        <button
          type="button"
          tabIndex={-1}
          aria-label="Chuyển sang đăng nhập cho bệnh nhân"
          onClick={() => select("patient")}
          onMouseEnter={() => setPeek(true)}
          onMouseLeave={() => setPeek(false)}
          className="absolute inset-y-0 left-0 z-10 flex w-[12%] cursor-pointer items-center justify-center xl:w-[7%]"
        >
          <span className="inline-flex rotate-180 items-center gap-2 text-sm font-extrabold tracking-[0.12em] text-teal-800 [writing-mode:vertical-rl] dark:text-teal-200">
            BỆNH NHÂN
            <ArrowDown className="size-4" strokeWidth={2.4} aria-hidden="true" />
          </span>
        </button>
      ) : null}

      {/* Tin nhắn tiếp sức: bong bóng của người bệnh hoá thành thẻ ca */}
      <div
        aria-hidden="true"
        className={cn(
          "absolute z-20 w-[min(272px,calc(80%-24px))] xl:w-96",
          BATON_POSITION[side],
          animate && `transition-[left,bottom,translate] duration-[1100ms] ${PAN_EASE} motion-reduce:transition-none`,
        )}
      >
        {switching ? (
          <span className="login-rise absolute bottom-full left-0 mb-2 inline-flex min-h-8 items-center gap-2 whitespace-nowrap rounded-full bg-white px-4 text-sm font-bold text-slate-900 shadow-[0_10px_24px_-14px_rgb(15_23_42/0.6)]">
            <LoaderCircle className={cn("size-4 motion-safe:animate-spin", SIDE_ACCENT[side].ink)} aria-hidden="true" />
            {isPatient ? "Về phía người bệnh" : "Chuyển tới điều dưỡng trực"}
          </span>
        ) : null}
        <div className="login-float grid">
          <div
            className={cn(
              "col-start-1 row-start-1 rounded-[20px_20px_6px_20px] bg-teal-700 p-4 text-white shadow-[0_18px_36px_-18px_rgb(15_118_110/0.8)]",
              fade,
              isPatient ? "opacity-100" : "opacity-0",
            )}
          >
            <p className="text-sm font-medium leading-5 xl:text-base xl:leading-6">
              <span className="xl:hidden">Bố tôi đau ngực, vã mồ hôi.</span>
              <span className="hidden xl:inline">Bố tôi đau thắt ngực, vã mồ hôi từ 20 phút trước.</span>
            </p>
            <p className="mt-2 text-right text-sm text-teal-100">Đã gửi · 08:15</p>
          </div>
          <div
            className={cn(
              "col-start-1 row-start-1 flex items-center gap-4 rounded-2xl border-[1.5px] border-rose-400 bg-slate-900 p-4 shadow-[0_18px_40px_-16px_rgb(251_113_133/0.6)]",
              fade,
              isPatient ? "opacity-0" : "opacity-100",
            )}
          >
            <span className="relative flex size-10 shrink-0 items-center justify-center rounded-xl bg-rose-700 xl:size-11">
              <span className="login-halo absolute inset-0 rounded-xl border-2 border-rose-400" style={{ animationDuration: "2s" }} />
              <ShieldAlert className="size-5 text-white" aria-hidden="true" />
            </span>
            <span className="flex min-w-0 flex-col">
              <span className="text-sm font-extrabold uppercase tracking-wide text-rose-300">
                Cần xem ngay<span className="hidden xl:inline"> · vừa tới</span>
              </span>
              <span className="text-sm font-semibold text-slate-50 xl:text-base">
                <span className="xl:hidden">Đau ngực, vã mồ hôi</span>
                <span className="hidden xl:inline">Đau thắt ngực, vã mồ hôi · 20 phút</span>
              </span>
              <span className="hidden text-sm text-slate-400 xl:block">Người nhà khai · chưa có mức ESI</span>
            </span>
          </div>
        </div>
      </div>

      {welcome ? <StageWelcome kind={welcome} /> : null}
    </section>
  );
}

function AssistantAvatar() {
  return (
    <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-teal-700 xl:size-9">
      <Sparkles className="size-4 text-white" aria-hidden="true" />
    </span>
  );
}

function JourneyStep({ label, state }: { label: string; state: JourneyState }) {
  return (
    <div className="flex w-28 flex-col items-center gap-2">
      {state === "done" ? (
        <span className="flex size-8 items-center justify-center rounded-full bg-teal-700">
          <Check className="size-4 text-white" strokeWidth={3} aria-hidden="true" />
        </span>
      ) : null}
      {state === "current" ? (
        <span className="relative size-8 rounded-full border-[3px] border-teal-700 bg-white dark:border-teal-400 dark:bg-teal-950">
          <span className="login-ping absolute -inset-[3px] rounded-full border-2 border-teal-700 dark:border-teal-400" style={{ animationDuration: "2s" }} />
        </span>
      ) : null}
      {state === "next" ? (
        <span className="size-8 rounded-full border-2 border-dashed border-teal-300 dark:border-teal-700" />
      ) : null}
      <span
        className={cn(
          "whitespace-nowrap text-center text-sm",
          state === "current"
            ? "font-bold text-teal-950 dark:text-teal-50"
            : "font-semibold text-teal-900/80 dark:text-teal-100/80",
        )}
      >
        {label}
      </span>
    </div>
  );
}

function QueueCard({ row }: { row: QueueRow }) {
  const theme = esiTheme(row.esi);
  return (
    <div
      className={cn(
        "login-rise relative h-14 items-center gap-4 overflow-hidden rounded-2xl border border-slate-700/60 bg-slate-900 px-4 xl:h-16",
        row.wideOnly ? "hidden xl:flex" : "flex",
      )}
      style={delay(row.delayMs)}
    >
      <span
        className={cn(
          "flex size-10 shrink-0 flex-col items-center justify-center rounded-xl xl:size-11",
          theme.rail,
          row.ink,
        )}
      >
        <span className="text-sm font-extrabold leading-none">ESI</span>
        <span className="text-lg font-extrabold leading-none">{row.esi}</span>
      </span>
      <span className="flex min-w-0 flex-col">
        <span className="truncate text-base font-semibold text-slate-50">{row.title}</span>
        <span className="truncate text-sm text-slate-400">{row.meta}</span>
      </span>
      <span className="absolute inset-x-4 bottom-0 h-1 rounded-full bg-slate-700/60">
        <span
          className={cn("login-grow block h-full rounded-full", theme.rail)}
          style={{ width: row.waited, ...delay(row.delayMs + 200) }}
        />
      </span>
    </div>
  );
}

function StageWelcome({ kind }: { kind: WelcomeKind }) {
  const copy = WELCOME_COPY[kind];
  const accent = SIDE_ACCENT[accentSideForWelcome(kind)];

  return (
    <div
      aria-hidden="true"
      className="absolute inset-0 z-30 flex items-center justify-center bg-slate-950/45 p-4 animate-in fade-in duration-500 motion-reduce:animate-none xl:p-8"
    >
      <div
        className="login-rise w-full max-w-md rounded-3xl bg-white p-6 shadow-[0_40px_80px_-40px_rgb(2_6_23/0.7)] xl:p-8 dark:bg-slate-900"
        style={delay(150)}
      >
        <p className={cn("text-sm font-extrabold uppercase tracking-wider", accent.ink)}>{copy.eyebrow}</p>
        <p className="mt-2 text-xl font-extrabold tracking-tight text-slate-950 xl:text-2xl dark:text-white">
          {copy.title}
        </p>
        <ul className="mt-4">
          {copy.items.map((item, index) => (
            <li
              key={item.id}
              className="flex items-center gap-4 border-t border-slate-100 py-2 dark:border-slate-800"
            >
              <span
                className={cn("login-pop flex size-8 shrink-0 items-center justify-center rounded-full text-white", accent.fill)}
                style={delay(350 + index * 200)}
              >
                <Check className="size-4" strokeWidth={3} aria-hidden="true" />
              </span>
              <span
                className="login-rise text-base font-semibold text-slate-900 dark:text-slate-100"
                style={delay(350 + index * 200)}
              >
                {item.label}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
