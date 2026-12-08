import Link from "next/link";
import { ArrowLeft, ChevronRight, IdCard, MapPin, Navigation, PhoneCall, TriangleAlert } from "lucide-react";

import { PATIENT_HOME_HREF } from "@/components/patient/shell/patient-nav";
import { journeyStations } from "@/lib/care-journey";
import { buildMapsSearchUrl } from "@/lib/maps";

import { WayfindingBand } from "./WayfindingBand";

/** Câu tìm của nút chỉ đường: nơi có cấp cứu, không phải mọi phòng khám. */
const EMERGENCY_HOSPITAL_QUERY = "bệnh viện có khoa cấp cứu gần đây";

const WHILE_WAITING = [
  { key: "posture", text: "Ngồi hoặc nằm ở tư thế dễ chịu nhất, nới lỏng quần áo." },
  { key: "no-driving", text: "Không tự lái xe đến viện." },
  { key: "helper", text: "Nhờ người ở cạnh mở sẵn cửa, mang theo thuốc đang dùng và giấy tờ tùy thân." },
] as const;

/**
 * Lối cấp cứu tự khai, mở từ vạch đỏ trên sơ đồ "Hôm nay": người bệnh thấy
 * mình có dấu hiệu nguy hiểm. Vạch dẫn đường chuyển đỏ và nối thẳng tới trạm
 * "Cấp cứu"; việc chính là gọi 115, nút gọi ghim ở đáy màn trên điện thoại.
 *
 * Đây là chỗ thứ ba nút gọi 115 được phép xuất hiện, cạnh phiên đã bị gắn cờ
 * và kết quả ESI 1/2: chính người bệnh vừa báo có dấu hiệu nguy hiểm. Hệ
 * thống không tự gọi thay ai, và lối "chọn nhầm" luôn ở ngay đó.
 */
export function EmergencyExit() {
  return (
    <div className="mx-auto flex w-full max-w-2xl flex-col gap-6 pb-8">
      <WayfindingBand stations={journeyStations(1)} emergency />

      <section
        role="alert"
        aria-live="assertive"
        aria-labelledby="emergency-title"
        className="wf-rise flex flex-col gap-4 rounded-3xl border-2 border-rose-300 bg-card p-6 dark:border-rose-800"
      >
        <div className="flex items-center gap-4">
          <span aria-hidden="true" className="relative size-14 shrink-0">
            <span className="wf-mo wf-ring absolute inset-0 rounded-full bg-rose-500" />
            <span className="relative flex size-14 items-center justify-center rounded-full bg-rose-600 text-white dark:bg-rose-500">
              <TriangleAlert className="size-7" />
            </span>
          </span>
          <h1 id="emergency-title" className="text-2xl font-extrabold leading-8 tracking-tight text-rose-950 dark:text-rose-100">
            Có dấu hiệu nguy hiểm? Gọi 115 ngay
          </h1>
        </div>
        <p className="text-base leading-6 text-foreground">
          Đau ngực, khó thở dữ dội, yếu liệt nửa người, co giật, ngất hoặc lơ mơ là dấu hiệu nguy hiểm. Đừng chờ trợ lý
          hay điều dưỡng xem hồ sơ: gọi 115, hoặc nhờ người đưa bạn đến cơ sở cấp cứu gần nhất.
        </p>
      </section>

      {/* Ngay dưới lời báo động, nên vẫn trong màn hình đầu tiên của cả điện
          thoại nhỏ: không phải cuộn mới thấy nút gọi. */}
      <a
        href="tel:115"
        aria-label="Gọi Tổng đài Cấp cứu Quốc gia 115"
        className="relative flex min-h-16 items-center justify-center gap-4 rounded-2xl bg-rose-600 px-6 text-xl font-extrabold text-white shadow-[0_12px_24px_-12px_rgba(225,29,72,0.9)] transition-colors duration-[180ms] hover:bg-rose-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 focus-visible:ring-offset-2 focus-visible:ring-offset-background"
      >
        <span aria-hidden="true" className="wf-mo wf-ring-soft absolute inset-0 rounded-2xl border-2 border-rose-600" />
        <PhoneCall className="size-6" aria-hidden="true" />
        Gọi 115 ngay
      </a>

      <section
        aria-labelledby="while-waiting-title"
        className="wf-rise rounded-3xl border border-border bg-card px-6 py-4"
        style={{ animationDelay: "0.15s" }}
      >
        <h2 id="while-waiting-title" className="text-lg font-extrabold leading-7 text-foreground">
          Trong lúc chờ xe cấp cứu
        </h2>
        <ol className="mt-2 flex list-decimal flex-col gap-2 pl-6 text-base leading-6 text-foreground">
          {WHILE_WAITING.map((item) => (
            <li key={item.key}>{item.text}</li>
          ))}
        </ol>
      </section>

      <section
        aria-labelledby="nearest-er-title"
        className="wf-rise flex flex-col gap-4 rounded-3xl border border-rose-200 bg-card p-4 sm:flex-row sm:items-center dark:border-rose-900"
        style={{ animationDelay: "0.3s" }}
      >
        <div className="flex min-w-0 flex-1 items-center gap-4">
          <span
            aria-hidden="true"
            className="flex size-12 shrink-0 items-center justify-center rounded-2xl bg-rose-50 text-rose-700 dark:bg-rose-950/40 dark:text-rose-300"
          >
            <MapPin className="size-[22px]" />
          </span>
          <div className="min-w-0 flex-1">
            <h2 id="nearest-er-title" className="text-base font-bold leading-6 text-foreground">
              Bệnh viện có cấp cứu gần bạn
            </h2>
            <p className="text-sm leading-5 text-muted-foreground">Mở bản đồ để đọc địa chỉ cho tổng đài hoặc người đưa bạn đi.</p>
          </div>
        </div>
        {/* Trên điện thoại nút rộng hết thẻ ở hàng dưới, chữ phía trên không bị bóp. */}
        <a
          href={buildMapsSearchUrl(EMERGENCY_HOSPITAL_QUERY)}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex min-h-11 shrink-0 items-center justify-center gap-2 rounded-xl border border-rose-300 bg-card px-4 text-sm font-bold text-rose-800 transition-colors duration-[180ms] hover:bg-rose-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 dark:border-rose-800 dark:text-rose-200 dark:hover:bg-rose-950/40"
        >
          <Navigation className="size-4" aria-hidden="true" />
          Chỉ đường
          <span className="sr-only">(mở trong thẻ mới)</span>
        </a>
      </section>

      {/* Nhân viên cấp cứu sẽ hỏi dị ứng, thuốc, bệnh nền: thẻ trả lời thay. */}
      <Link
        href="/profile/medical-id"
        className="wf-rise flex min-h-14 items-center gap-4 rounded-2xl border border-border bg-card px-4 text-base font-bold text-foreground transition-colors duration-[180ms] hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
        style={{ animationDelay: "0.45s" }}
      >
        <IdCard className="size-5 shrink-0 text-rose-600 dark:text-rose-400" aria-hidden="true" />
        <span className="flex min-w-0 flex-1 flex-col">
          <span>Thẻ y tế khẩn cấp</span>
          <span className="text-sm font-normal text-muted-foreground">Đưa cho nhân viên y tế: dị ứng, thuốc, người thân</span>
        </span>
        <ChevronRight className="size-5 shrink-0 text-muted-foreground" aria-hidden="true" />
      </Link>

      <Link
        href={PATIENT_HOME_HREF}
        className="inline-flex min-h-11 items-center justify-center gap-2 self-center rounded-xl px-4 text-base font-semibold text-muted-foreground underline underline-offset-4 transition-colors duration-[180ms] hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
      >
        <ArrowLeft className="size-4" aria-hidden="true" />
        Tôi chọn nhầm, quay lại
      </Link>
    </div>
  );
}
