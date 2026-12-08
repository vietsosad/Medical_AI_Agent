"use client";

import { useMemo, useState, useSyncExternalStore } from "react";
import { MessageCircleQuestion, ShieldCheck, Users } from "lucide-react";
import { motion } from "framer-motion";

import { isOwnProfile } from "@/components/patient/history-model";
import { useActiveProfile } from "@/components/patient/shell/use-active-profile";
import { homeJourney, latestSession, profileCompleteness } from "@/lib/care-journey";
import { followUpPromptSession } from "@/lib/care-plan";
import { DURATION, EASE_OUT, staggerDelay } from "@/lib/motion";
import { useSimpleTriageSessions } from "@/queries/useSimpleTriageQueries";
import { useAuthStore } from "@/store/useAuthStore";

import { FollowUpPromptCard } from "@/components/patient/care/FollowUpPromptCard";
import { FloorMap } from "@/components/patient/wayfinding/FloorMap";
import { NextStepCard } from "@/components/patient/wayfinding/NextStepCard";

import { FamilyCard } from "./FamilyCard";
import { HealthProfileCard } from "./HealthProfileCard";
import { heroCopy, homeStations, wayfindingLine } from "./home-copy";
import { LastSessionCard } from "./LastSessionCard";

function greetingFor(hour: number): string {
  if (hour < 11) return "Chào buổi sáng";
  if (hour < 14) return "Chào buổi trưa";
  if (hour < 18) return "Chào buổi chiều";
  return "Chào buổi tối";
}

/** Tên gọi thân mật theo cách người Việt gọi nhau: tên riêng, chữ cuối cùng. */
function givenName(fullName: string | undefined): string | null {
  const words = fullName?.trim().split(/\s+/).filter(Boolean) ?? [];
  return words.length ? words[words.length - 1] : null;
}

/**
 * Sơ đồ và "Việc tiếp theo": xếp chồng trên điện thoại, đứng cạnh nhau từ máy
 * tính bảng, rồi xếp chồng lại trên máy tính rộng khi sơ đồ chuyển sang bốn
 * phòng nằm ngang.
 */
const MAP_GRID = "grid grid-cols-1 gap-6 md:grid-cols-[minmax(0,24rem)_minmax(0,1fr)] md:items-start xl:grid-cols-1";

const KNOW_TILES = [
  {
    key: "no-diagnosis",
    icon: ShieldCheck,
    title: "Trợ lý không chẩn đoán",
    body: "Trợ lý chỉ hỏi và ghi lại. Mức ưu tiên cuối cùng do điều dưỡng xác nhận.",
  },
  {
    key: "unknown-ok",
    icon: MessageCircleQuestion,
    title: "Không chắc thì cứ nói “không rõ”",
    body: "Trợ lý chuyển sang câu khác, không đoán thay bạn.",
  },
  {
    key: "family",
    icon: Users,
    title: "Khai hộ người thân",
    body: "Chọn đúng hồ sơ trước khi bắt đầu để thông tin không bị lẫn.",
  },
] as const;

function HomeSkeleton() {
  return (
    <div aria-busy="true" aria-label="Đang tải trang Hôm nay" className="flex flex-col gap-6">
      <div className={MAP_GRID}>
        <div className="skeleton-sweep relative h-96 overflow-hidden rounded-3xl bg-muted" />
        <div className="skeleton-sweep relative h-56 overflow-hidden rounded-3xl bg-muted" />
      </div>
      <div className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3">
        {[0, 1, 2].map((item) => (
          <div key={item} className="skeleton-sweep relative h-72 overflow-hidden rounded-3xl bg-muted" />
        ))}
      </div>
    </div>
  );
}

/**
 * Đồng hồ theo phút cho câu "kết quả còn mới không" (24 giờ). Đọc qua
 * `useSyncExternalStore` thay vì chép `Date.now()` vào state: giá trị làm tròn
 * xuống đầu phút nên giữ nguyên giữa các lần dựng trong cùng một phút.
 */
function subscribeMinute(onChange: () => void): () => void {
  const timer = window.setInterval(onChange, 60_000);
  return () => window.clearInterval(timer);
}

function currentMinute(): number {
  return Math.floor(Date.now() / 60_000) * 60_000;
}

/** Máy chủ chưa có dữ liệu phiên (tải ở trình duyệt), nên mốc này không ảnh hưởng gì hiển thị. */
function serverMinute(): number {
  return 0;
}

/**
 * Màn "Hôm nay": điểm vào của người bệnh sau khi đăng nhập, thay cho trang chủ
 * giới thiệu sản phẩm. Trên cùng là sơ đồ tầng của lượt khám (bốn phòng nối
 * bằng vạch dẫn đường, một lối cấp cứu) với đúng một việc nên làm tiếp; bên
 * dưới là thẻ sức khỏe, lần trò chuyện gần nhất và gia đình, tất cả theo hồ sơ
 * đang xem.
 */
export function PatientHome() {
  const user = useAuthStore((state) => state.user);
  const { profiles, active, isLoading: profilesLoading, setActive } = useActiveProfile();
  const sessionsQuery = useSimpleTriageSessions();
  const now = useSyncExternalStore(subscribeMinute, currentMinute, serverMinute);

  const sessions = useMemo(() => sessionsQuery.data ?? [], [sessionsQuery.data]);
  const pool = useMemo(
    () =>
      active
        ? sessions.filter(
            (session) => session.profile_id === active.id || (session.profile_id === null && isOwnProfile(active)),
          )
        : sessions,
    [sessions, active],
  );
  const latest = useMemo(() => latestSession(pool), [pool]);
  const completeness = useMemo(() => profileCompleteness(active), [active]);
  const journey = useMemo(() => homeJourney(latest, completeness, now), [latest, completeness, now]);
  const copy = useMemo(() => heroCopy(journey, completeness, active?.id), [journey, completeness, active?.id]);
  const stations = useMemo(() => homeStations(journey, completeness), [journey, completeness]);
  // "Hôm nay bạn thấy thế nào?": chỉ tính khi đã biết giờ của người dùng. Ca
  // vừa trả lời không còn được nhắc nữa, nhưng thẻ của nó ở lại tới khi rời
  // trang để người bệnh thấy lời cảm ơn thay vì thẻ biến mất ngay dưới ngón tay.
  const [answeredId, setAnsweredId] = useState<string | null>(null);
  const followUpSession = useMemo(() => {
    if (now === 0) return null;
    const answered = answeredId ? pool.find((session) => session.session_id === answeredId) : undefined;
    return answered ?? followUpPromptSession(pool, now);
  }, [pool, now, answeredId]);

  // 0 = mốc của máy chủ lúc hydrate: chưa biết giờ của người dùng nên chào chung, không đoán buổi.
  const date = now === 0 ? null : new Date(now);
  const name = givenName(user?.name);
  const loading = profilesLoading || sessionsQuery.isLoading;

  return (
    <div className="page-enter flex flex-col gap-8 pb-8">
      <header className="flex flex-col gap-1">
        <p className="text-sm font-semibold uppercase tracking-wide text-brand" suppressHydrationWarning>
          {date ? date.toLocaleDateString("vi-VN", { weekday: "long", day: "2-digit", month: "2-digit" }) : " "}
        </p>
        <h1 className="text-3xl font-bold tracking-tight text-foreground" suppressHydrationWarning>
          {date ? greetingFor(date.getHours()) : "Xin chào"}
          {name ? `, ${name}` : ""}
        </h1>
        {!loading && <p className="text-base leading-6 text-muted-foreground">{wayfindingLine(journey)}</p>}
      </header>

      {loading ? (
        <HomeSkeleton />
      ) : (
        <>
          {followUpSession && (
            <motion.div
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: DURATION.gentle, ease: EASE_OUT }}
            >
              <FollowUpPromptCard
                key={followUpSession.session_id}
                session={followUpSession}
                now={now}
                onAnswered={setAnsweredId}
              />
            </motion.div>
          )}

          <div className={MAP_GRID}>
            <FloorMap stations={stations} />
            <NextStepCard copy={copy} />
          </div>

          <div className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3">
            {[
              <HealthProfileCard key="health" profile={active} completeness={completeness} className="h-full" />,
              <LastSessionCard key="last" session={latest} profileId={active?.id} className="h-full" />,
              <FamilyCard key="family" profiles={profiles} activeId={active?.id ?? null} onSelect={setActive} className="h-full" />,
            ].map((card, index) => (
              <motion.div
                key={card.key}
                initial={{ opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: DURATION.gentle, ease: EASE_OUT, delay: staggerDelay(index, 0.15) }}
                className="min-w-0 transition-transform duration-[280ms] ease-out hover:-translate-y-1"
              >
                {card}
              </motion.div>
            ))}
          </div>

          {sessionsQuery.isError && (
            <p role="status" className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-950 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100">
              Chưa tải được lịch sử trò chuyện. Hành trình đang hiện như một lần trò chuyện mới.
            </p>
          )}
        </>
      )}

      <section aria-labelledby="know-title" className="flex flex-col gap-4">
        <h2 id="know-title" className="text-lg font-bold text-foreground">Điều bạn nên biết</h2>
        <ul className="grid grid-cols-1 gap-4 md:grid-cols-3">
          {KNOW_TILES.map((tile) => {
            const Icon = tile.icon;
            return (
              <li key={tile.key} className="flex gap-4 rounded-2xl border border-border bg-card p-4">
                <Icon className="mt-1 size-5 shrink-0 text-brand" aria-hidden="true" />
                <span className="flex flex-col gap-1">
                  <strong className="text-base font-semibold text-foreground">{tile.title}</strong>
                  <span className="text-sm leading-6 text-muted-foreground">{tile.body}</span>
                </span>
              </li>
            );
          })}
        </ul>
      </section>
    </div>
  );
}
