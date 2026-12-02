"use client";

import { AnimatePresence, motion } from "framer-motion";
import { ChartColumnStacked, Stethoscope, Users } from "lucide-react";
import { useState, type CSSProperties } from "react";

import { DURATION, EASE_OUT, staggerDelay } from "@/lib/motion";
import { cn } from "@/lib/utils";
import type { SimplePatientMixDTO, SimplePatientMixEsiKey } from "@/types/simple-nurse";

import { formatCount, formatDay, niceCountAxis, percentOf, shareOf } from "./dashboard-model";
import { type ChartView, DashboardPanel, EmptyNote, MarkTooltip, SeriesSwatch, useMarkFocus, ViewSwitch } from "./primitives";

/**
 * ============================================================================
 * QUY MÔ VÀ ĐẶC ĐIỂM NGƯỜI BỆNH
 * ============================================================================
 *
 * Ba khung đọc từ khối `patient_mix` của `GET /nurse-simple/dashboard` (xem
 * đầu `src/services/simple_nurse_patient_mix.py`):
 *
 * 1. Quy mô: bao nhiêu phiên, bao nhiêu người có hồ sơ, bao nhiêu tài khoản;
 *    ai đang khai (tự khai, khai hộ người thân, không gắn hồ sơ); và số phiên
 *    mỗi ngày chia theo mức AI đề xuất -- cột chồng, ESI 1 nằm sát đáy.
 * 2. Tháp tuổi × giới: mỗi thẻ hồ sơ tính một lần.
 * 3. Triệu chứng hay gặp: số phiên có triệu chứng đó lúc kết thúc.
 *
 * Mức trên cột là mức AI ĐỀ XUẤT, không phải mức điều dưỡng chốt; tên khung và
 * chú giải giữ đúng cách gọi đó.
 */

const ESI_SERIES: ReadonlyArray<{ key: SimplePatientMixEsiKey; label: string; color: string }> = [
  { key: "1", label: "ESI 1", color: "var(--viz-esi-1)" },
  { key: "2", label: "ESI 2", color: "var(--viz-esi-2)" },
  { key: "3", label: "ESI 3", color: "var(--viz-esi-3)" },
  { key: "4", label: "ESI 4", color: "var(--viz-esi-4)" },
  { key: "5", label: "ESI 5", color: "var(--viz-esi-5)" },
  { key: "INSUFFICIENT", label: "Chưa đủ dữ liệu", color: "var(--viz-esi-none)" },
];

const NARRATOR_SERIES = [
  { key: "self_reported", label: "Tự khai cho mình", color: "var(--viz-slot-1)" },
  { key: "on_behalf", label: "Khai hộ người thân", color: "var(--viz-slot-2)" },
  { key: "unlinked", label: "Không gắn hồ sơ", color: "var(--viz-esi-none)" },
] as const;

const SEX_SERIES = [
  { key: "male", label: "Nam", color: "var(--viz-slot-1)" },
  { key: "female", label: "Nữ", color: "var(--viz-slot-2)" },
] as const;

const PLOT_HEIGHT_CLASS = "h-48";

type DailyRow = { date: string; total: number; counts: Record<SimplePatientMixEsiKey, number> };

/** Bỏ khung bao: chuyển mảng `counts` thành bản đồ theo khóa, kèm tổng của ngày. */
export function dailyRows(mix: SimplePatientMixDTO): DailyRow[] {
  return mix.daily_esi.map((point) => {
    const counts = { "1": 0, "2": 0, "3": 0, "4": 0, "5": 0, INSUFFICIENT: 0 } as Record<SimplePatientMixEsiKey, number>;
    for (const count of point.counts) counts[count.key] = count.count;
    const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
    return { date: point.date, total, counts };
  });
}

/** Tổng của từng mức trên cả cửa sổ, cùng thứ tự với chú giải. */
export function esiTotals(rows: readonly DailyRow[]): Record<SimplePatientMixEsiKey, number> {
  const totals = { "1": 0, "2": 0, "3": 0, "4": 0, "5": 0, INSUFFICIENT: 0 } as Record<SimplePatientMixEsiKey, number>;
  for (const row of rows) for (const series of ESI_SERIES) totals[series.key] += row.counts[series.key];
  return totals;
}

function ageBandLabel(band: SimplePatientMixDTO["age_bands"][number]): string {
  return band.max_age === null ? `Từ ${band.min_age} tuổi` : `${band.min_age}–${band.max_age} tuổi`;
}

export function PatientMixSection({ mix, windowDays }: { mix: SimplePatientMixDTO; windowDays: number }) {
  return (
    <div className="flex flex-col gap-4">
      <PatientScalePanel mix={mix} windowDays={windowDays} />
      <div className="grid gap-4 xl:grid-cols-2">
        <AgePyramidPanel mix={mix} windowDays={windowDays} />
        <TopSymptomsPanel mix={mix} windowDays={windowDays} />
      </div>
    </div>
  );
}

// ============================================================================
// QUY MÔ: CON SỐ, NGƯỜI KHAI, PHIÊN THEO NGÀY × MỨC
// ============================================================================

function PatientScalePanel({ mix, windowDays }: { mix: SimplePatientMixDTO; windowDays: number }) {
  const [view, setView] = useState<ChartView>("chart");
  const rows = dailyRows(mix);
  const totals = esiTotals(rows);
  const urgent = totals["1"] + totals["2"];
  const narratorTotal = mix.narrator.self_reported + mix.narrator.on_behalf + mix.narrator.unlinked;

  const figures = [
    { value: mix.sessions, label: "phiên sàng lọc kết thúc", sub: `trong ${windowDays} ngày qua` },
    { value: mix.profiles, label: "người có hồ sơ", sub: "mỗi thẻ hồ sơ tính một lần" },
    { value: mix.accounts, label: "tài khoản đã gửi phiên", sub: "kể cả phiên không gắn hồ sơ" },
    { value: urgent, label: "phiên AI đề xuất ESI 1–2", sub: `${percentOf(urgent, mix.sessions)} số phiên` },
  ];

  return (
    <DashboardPanel
      id="patient-scale"
      order={6}
      title="Quy mô người bệnh"
      subtitle={`Ai đã dùng trợ lý sàng lọc trong ${windowDays} ngày qua, và mức AI đề xuất mỗi ngày.`}
      action={mix.sessions > 0 ? <ViewSwitch id="patient-scale-view" label="Cách xem số phiên theo ngày" view={view} onChange={setView} chartIcon={ChartColumnStacked} /> : undefined}
    >
      {mix.sessions === 0 ? (
        <EmptyNote icon={Users}>Chưa có phiên nào kết thúc trong {windowDays} ngày qua.</EmptyNote>
      ) : (
        <div className="flex flex-col gap-6">
          <dl className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            {figures.map((figure, index) => (
              <motion.div
                key={figure.label}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: DURATION.base, ease: EASE_OUT, delay: staggerDelay(index, 0.1) }}
                className="flex flex-col gap-1 border-l-2 border-border pl-4"
              >
                <dt className="order-2 text-sm font-semibold leading-5 text-foreground">{figure.label}</dt>
                <dd className="order-1 text-3xl font-bold leading-tight tracking-tight tabular-nums text-foreground">
                  {formatCount(figure.value)}
                </dd>
                <dd className="order-3 text-sm leading-5 text-muted-foreground">{figure.sub}</dd>
              </motion.div>
            ))}
          </dl>

          <NarratorBar mix={mix} total={narratorTotal} />

          <div>
            <h4 className="text-sm font-semibold leading-6 text-foreground">Số phiên mỗi ngày, theo mức AI đề xuất</h4>
            <ul role="list" aria-label="Chú giải" className="mt-2 flex flex-wrap gap-x-4 gap-y-2">
              {ESI_SERIES.map((series) => (
                <li key={series.key} className="flex items-center gap-2 text-sm leading-6 text-foreground">
                  <SeriesSwatch color={series.color} />
                  {series.label}
                  <span className="tabular-nums text-muted-foreground">{formatCount(totals[series.key])}</span>
                </li>
              ))}
            </ul>
            <AnimatePresence mode="wait" initial={false}>
              <motion.div
                key={view}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: DURATION.quick, ease: EASE_OUT }}
              >
                {view === "chart" ? <DailyEsiColumns rows={rows} /> : <DailyEsiTable rows={rows} />}
              </motion.div>
            </AnimatePresence>
            <p className="mt-4 text-sm leading-6 text-muted-foreground">
              Mức trên cột là mức AI đề xuất lúc kết thúc phiên, chưa phải mức điều dưỡng chốt. Mỗi ngày tính theo giờ
              UTC như biểu đồ khối lượng; ngày cuối tính đến lúc cập nhật.
            </p>
          </div>
        </div>
      )}
    </DashboardPanel>
  );
}

function NarratorBar({ mix, total }: { mix: SimplePatientMixDTO; total: number }) {
  return (
    <div>
      <h4 className="text-sm font-semibold leading-6 text-foreground">Ai đang khai</h4>
      <div
        role="img"
        aria-label={NARRATOR_SERIES.map((series) => `${series.label}: ${mix.narrator[series.key]} phiên`).join(", ")}
        className="mt-2 flex h-3 w-full gap-0.5 overflow-hidden rounded-full bg-muted"
      >
        {NARRATOR_SERIES.map((series, index) => {
          const share = shareOf(mix.narrator[series.key], total);
          if (share === 0) return null;
          return (
            <motion.span
              key={series.key}
              initial={{ flexGrow: 0 }}
              animate={{ flexGrow: share }}
              transition={{ duration: DURATION.slow, ease: EASE_OUT, delay: staggerDelay(index, 0.2) }}
              style={{ backgroundColor: series.color, flexBasis: 0 }}
              className="h-full"
            />
          );
        })}
      </div>
      <ul role="list" className="mt-2 flex flex-wrap gap-x-6 gap-y-1">
        {NARRATOR_SERIES.map((series) => (
          <li key={series.key} className="flex items-center gap-2 text-sm leading-6 text-foreground">
            <SeriesSwatch color={series.color} />
            {series.label}
            <span className="font-semibold tabular-nums">{formatCount(mix.narrator[series.key])}</span>
            <span className="text-muted-foreground">({percentOf(mix.narrator[series.key], total)})</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function DailyEsiColumns({ rows }: { rows: DailyRow[] }) {
  const max = rows.reduce((peak, row) => Math.max(peak, row.total), 0);
  const axis = niceCountAxis(max);
  const keys = rows.map((row) => row.date);
  const { shownKey, markProps } = useMarkFocus(keys);
  const activeIndex = shownKey === null ? -1 : keys.indexOf(shownKey);
  const active = activeIndex >= 0 ? rows[activeIndex] : undefined;
  const tickEvery = Math.max(1, Math.ceil(rows.length / 7));

  return (
    <div className="mt-4 grid grid-cols-[2rem_minmax(0,1fr)] gap-x-2">
      <div aria-hidden="true" className={cn("relative", PLOT_HEIGHT_CLASS)}>
        {axis.ticks.map((tick) => (
          <span
            key={tick}
            style={{ bottom: `${(tick / axis.top) * 100}%` }}
            className="absolute right-0 translate-y-1/2 text-sm leading-none tabular-nums text-muted-foreground"
          >
            {formatCount(tick)}
          </span>
        ))}
      </div>

      <div className={cn("relative", PLOT_HEIGHT_CLASS)}>
        {axis.ticks.map((tick) => (
          <span
            key={tick}
            aria-hidden="true"
            style={{ bottom: `${(tick / axis.top) * 100}%` }}
            className={cn("absolute inset-x-0 h-px", tick === 0 ? "bg-[var(--viz-axis)]" : "bg-[var(--viz-grid)]")}
          />
        ))}

        <div role="list" aria-label="Số phiên kết thúc mỗi ngày, chia theo mức AI đề xuất" className="relative flex h-full items-end gap-0.5">
          {rows.map((row, index) => {
            const parts = ESI_SERIES.filter((series) => row.counts[series.key] > 0);
            return (
              <div
                key={row.date}
                role="listitem"
                aria-label={`Ngày ${formatDay(row.date)}: ${row.total} phiên${
                  parts.length ? `, ${parts.map((series) => `${series.label} ${row.counts[series.key]}`).join(", ")}` : ""
                }`}
                {...markProps(row.date)}
                className="group relative flex h-full min-w-0 flex-1 cursor-default items-end justify-center rounded-t-[4px] outline-hidden focus-visible:ring-2 focus-visible:ring-brand"
              >
                {row.total > 0 ? (
                  <span
                    aria-hidden="true"
                    style={
                      {
                        height: `${(row.total / axis.top) * 100}%`,
                        // Cùng dạng inset với khung hình mở đầu của col-reveal, để trình duyệt nội suy được.
                        clipPath: "inset(0 0 0 0 round 4px 4px 0 0)",
                        "--col-delay": `${Math.min(index, 30) * 16}ms`,
                      } as CSSProperties
                    }
                    className="col-reveal flex w-full max-w-6 flex-col-reverse gap-[2px] overflow-hidden rounded-t-[4px] group-hover:brightness-110 group-focus-visible:brightness-110"
                  >
                    {parts.map((series) => (
                      <span
                        key={series.key}
                        style={{ flexGrow: row.counts[series.key], flexBasis: 0, backgroundColor: series.color }}
                        className="min-h-[2px] w-full"
                      />
                    ))}
                  </span>
                ) : null}
              </div>
            );
          })}
        </div>

        <AnimatePresence>
          {active ? (
            <MarkTooltip key={active.date} anchor={((activeIndex + 0.5) / rows.length) * 100}>
              <span className="block text-sm leading-6 text-muted-foreground">
                Ngày {formatDay(active.date)}
                {activeIndex === rows.length - 1 ? " · đến lúc cập nhật" : ""}
              </span>
              <span className="block text-base font-bold leading-6 text-popover-foreground">
                {formatCount(active.total)} phiên
              </span>
              {ESI_SERIES.filter((series) => active.counts[series.key] > 0).map((series) => (
                <span key={series.key} className="flex items-center gap-2 text-sm leading-6 text-popover-foreground">
                  <SeriesSwatch color={series.color} />
                  <span className="font-semibold tabular-nums">{formatCount(active.counts[series.key])}</span>
                  {series.label}
                </span>
              ))}
            </MarkTooltip>
          ) : null}
        </AnimatePresence>
      </div>

      <span aria-hidden="true" />
      <div aria-hidden="true" className="mt-2 flex gap-0.5">
        {rows.map((row, index) => (
          <span key={row.date} className="min-w-0 flex-1 overflow-visible whitespace-nowrap text-center text-sm leading-6 tabular-nums text-muted-foreground">
            {(rows.length - 1 - index) % tickEvery === 0 ? formatDay(row.date) : ""}
          </span>
        ))}
      </div>
    </div>
  );
}

function DailyEsiTable({ rows }: { rows: DailyRow[] }) {
  return (
    <div className="mt-4 max-h-80 overflow-auto">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">Số phiên kết thúc mỗi ngày, chia theo mức AI đề xuất</caption>
        <thead className="sticky top-0 bg-card">
          <tr className="border-b border-border">
            <th scope="col" className="py-2 pr-4 font-semibold text-muted-foreground">
              Ngày
            </th>
            {ESI_SERIES.map((series) => (
              <th key={series.key} scope="col" className="whitespace-nowrap py-2 pl-4 text-right font-semibold text-muted-foreground">
                {series.label}
              </th>
            ))}
            <th scope="col" className="py-2 pl-4 text-right font-semibold text-muted-foreground">
              Tổng
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {rows.map((row) => (
            <tr key={row.date}>
              <th scope="row" className="py-2 pr-4 font-medium tabular-nums text-foreground">
                {formatDay(row.date)}
              </th>
              {ESI_SERIES.map((series) => (
                <td key={series.key} className="py-2 pl-4 text-right tabular-nums text-foreground">
                  {formatCount(row.counts[series.key])}
                </td>
              ))}
              <td className="py-2 pl-4 text-right font-semibold tabular-nums text-foreground">{formatCount(row.total)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ============================================================================
// THÁP TUỔI × GIỚI
// ============================================================================

function AgePyramidPanel({ mix, windowDays }: { mix: SimplePatientMixDTO; windowDays: number }) {
  const bands = mix.age_bands;
  const peak = bands.reduce((best, band) => Math.max(best, band.male, band.female), 0);
  const onPyramid = bands.reduce((sum, band) => sum + band.male + band.female + band.unspecified, 0);
  const unspecified = bands.reduce((sum, band) => sum + band.unspecified, 0);
  const elderly = bands.filter((band) => band.min_age >= 65).reduce((sum, band) => sum + band.male + band.female + band.unspecified, 0);
  const children = bands.filter((band) => band.max_age !== null && band.max_age <= 14).reduce((sum, band) => sum + band.male + band.female + band.unspecified, 0);
  // Dải lớn tuổi nằm trên cùng, như tháp dân số.
  const ordered = [...bands].reverse();

  return (
    <DashboardPanel
      id="age-pyramid"
      order={6}
      title="Tuổi và giới của người bệnh"
      subtitle={`${formatCount(mix.profiles)} người có hồ sơ trong ${windowDays} ngày qua; mỗi người tính một lần.`}
    >
      {onPyramid === 0 ? (
        <EmptyNote icon={Users}>
          {mix.profiles === 0
            ? "Chưa có phiên nào gắn thẻ hồ sơ, nên chưa biết tuổi và giới của người bệnh."
            : "Các hồ sơ có phiên chưa ghi tuổi hay ngày sinh."}
        </EmptyNote>
      ) : (
        <>
          <ul role="list" aria-label="Chú giải" className="flex flex-wrap gap-x-6 gap-y-2">
            {SEX_SERIES.map((series) => (
              <li key={series.key} className="flex items-center gap-2 text-sm leading-6 text-foreground">
                <SeriesSwatch color={series.color} />
                {series.label}
              </li>
            ))}
            {unspecified > 0 ? <li className="text-sm leading-6 text-muted-foreground">Cột phải: không ghi giới</li> : null}
          </ul>
          <table className="mt-4 w-full table-fixed border-separate border-spacing-y-1 text-sm">
            <caption className="sr-only">Số người bệnh theo dải tuổi và giới</caption>
            <thead className="sr-only">
              <tr>
                <th scope="col">Nam</th>
                <th scope="col">Dải tuổi</th>
                <th scope="col">Nữ</th>
                <th scope="col">Không ghi giới</th>
              </tr>
            </thead>
            <tbody>
              {ordered.map((band, index) => (
                <tr key={band.key}>
                  <td className="p-0">
                    <PyramidBar value={band.male} peak={peak} color={SEX_SERIES[0].color} side="left" index={index} />
                  </td>
                  <th scope="row" className="w-28 px-2 text-center text-sm font-medium leading-6 text-foreground">
                    {ageBandLabel(band)}
                  </th>
                  <td className="p-0">
                    <PyramidBar value={band.female} peak={peak} color={SEX_SERIES[1].color} side="right" index={index} />
                  </td>
                  <td className="w-10 pl-2 text-right tabular-nums text-muted-foreground">
                    {band.unspecified > 0 ? formatCount(band.unspecified) : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-4 text-sm leading-6 text-muted-foreground">
            Trẻ dưới 15 tuổi: <span className="font-semibold text-foreground">{formatCount(children)}</span> · Từ 65 tuổi:{" "}
            <span className="font-semibold text-foreground">{formatCount(elderly)}</span>
            {mix.age_unknown > 0 ? ` · ${formatCount(mix.age_unknown)} hồ sơ chưa ghi tuổi, không nằm trên tháp.` : "."}
            {mix.narrator.unlinked > 0 ? ` Phiên không gắn hồ sơ không có tuổi và giới nên không được tính.` : ""}
          </p>
        </>
      )}
    </DashboardPanel>
  );
}

function PyramidBar({
  value,
  peak,
  color,
  side,
  index,
}: {
  value: number;
  peak: number;
  color: string;
  side: "left" | "right";
  index: number;
}) {
  const width = peak > 0 ? (value / peak) * 100 : 0;
  return (
    <div className={cn("flex h-7 items-center gap-2", side === "left" ? "flex-row-reverse" : "flex-row")}>
      {value > 0 ? (
        <motion.span
          aria-hidden="true"
          initial={{ width: 0 }}
          animate={{ width: `${width}%` }}
          transition={{ duration: DURATION.slow, ease: EASE_OUT, delay: staggerDelay(index, 0.15) }}
          style={{ backgroundColor: color, maxWidth: "calc(100% - 2.5rem)" }}
          className={cn("h-full min-w-[4px]", side === "left" ? "rounded-l-[4px]" : "rounded-r-[4px]")}
        />
      ) : null}
      <span className="shrink-0 text-sm font-semibold tabular-nums text-foreground">{value > 0 ? formatCount(value) : ""}</span>
    </div>
  );
}

// ============================================================================
// TRIỆU CHỨNG HAY GẶP
// ============================================================================

function TopSymptomsPanel({ mix, windowDays }: { mix: SimplePatientMixDTO; windowDays: number }) {
  const concepts = mix.top_concepts;
  const peak = concepts.reduce((best, concept) => Math.max(best, concept.count), 0);

  return (
    <DashboardPanel
      id="top-symptoms"
      order={6}
      title="Triệu chứng hay gặp"
      subtitle={`Số phiên có triệu chứng đó lúc kết thúc, trên ${formatCount(mix.sessions_with_concepts)} phiên ghi nhận được triệu chứng trong ${windowDays} ngày qua.`}
    >
      {concepts.length === 0 ? (
        <EmptyNote icon={Stethoscope}>Chưa có phiên nào ghi nhận triệu chứng trong {windowDays} ngày qua.</EmptyNote>
      ) : (
        <>
          <ol className="flex flex-col gap-2">
            {concepts.map((concept, index) => (
              <li key={concept.concept_id} className="grid grid-cols-[minmax(0,10rem)_minmax(0,1fr)_auto] items-center gap-4">
                <span className="truncate text-sm font-medium leading-6 text-foreground" title={concept.label}>
                  {concept.label}
                </span>
                <span aria-hidden="true" className="relative h-3 rounded-full bg-muted">
                  <motion.span
                    initial={{ width: 0 }}
                    animate={{ width: `${peak > 0 ? (concept.count / peak) * 100 : 0}%` }}
                    transition={{ duration: DURATION.slow, ease: EASE_OUT, delay: staggerDelay(index, 0.15) }}
                    style={{ backgroundColor: "var(--viz-slot-1)" }}
                    className="absolute inset-y-0 left-0 min-w-[4px] rounded-full"
                  />
                </span>
                <span className="text-right text-sm leading-6 tabular-nums">
                  <span className="font-semibold text-foreground">{formatCount(concept.count)}</span>{" "}
                  <span className="text-muted-foreground">({percentOf(concept.count, mix.sessions_with_concepts)})</span>
                </span>
              </li>
            ))}
          </ol>
          <p className="mt-4 text-sm leading-6 text-muted-foreground">
            Một phiên có thể có nhiều triệu chứng, nên các tỉ lệ cộng lại có thể vượt 100%.
          </p>
        </>
      )}
    </DashboardPanel>
  );
}
