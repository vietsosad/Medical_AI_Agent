import { continueSessionHref, sessionDetailHref, sessionMessage } from "@/components/patient/HistorySessionCard";
import { triageStartHref } from "@/lib/agent-mode";
import {
  journeyStations,
  reviewDetail,
  type HomeJourney,
  type JourneyStage,
  type JourneyStation,
  type ProfileCompleteness,
} from "@/lib/care-journey";

export interface HeroAction {
  label: string;
  href: string;
}

export interface HeroCopy {
  title: string;
  body: string;
  primary: HeroAction;
  secondary: HeroAction;
}

/** Đường vào màn trò chuyện, chọn sẵn hồ sơ đang xem nếu có. */
export function startChatHref(profileId: string | null | undefined): string {
  const base = triageStartHref();
  return profileId ? `${base}?for=${encodeURIComponent(profileId)}` : base;
}

/**
 * Lời mời ở thẻ hành trình: luôn đúng một việc nên làm tiếp theo, kèm một lối
 * phụ. Chữ viết theo giọng người bệnh, không thuật ngữ.
 */
export function heroCopy(
  journey: HomeJourney,
  completeness: ProfileCompleteness,
  profileId: string | null | undefined,
): HeroCopy {
  const startChat = { label: "Bắt đầu trò chuyện", href: startChatHref(profileId) };
  const newChat = { label: "Bắt đầu cuộc mới", href: startChatHref(profileId) };
  const profile = { label: "Cập nhật hồ sơ", href: "/profile/ehr" };
  const session = journey.session;

  switch (journey.focus) {
    case "PROFILE": {
      const missing = completeness.missing.map((item) => item.label.toLowerCase()).join(", ");
      return {
        title: "Bắt đầu từ hồ sơ sức khỏe",
        body: `Vài thông tin nền giúp điều dưỡng đánh giá đúng hơn khi xem cuộc trò chuyện của bạn. Còn thiếu: ${missing}.`,
        primary: profile,
        secondary: { label: "Trò chuyện ngay", href: startChat.href },
      };
    }
    case "CONTINUE_CHAT":
      return {
        title: "Bạn có một cuộc trò chuyện đang dở",
        body: session
          ? `“${sessionMessage(session)}”. Trợ lý vẫn giữ những gì bạn đã kể, bạn chỉ cần trả lời tiếp.`
          : "Trợ lý vẫn giữ những gì bạn đã kể, bạn chỉ cần trả lời tiếp.",
        primary: { label: "Tiếp tục trò chuyện", href: session ? continueSessionHref(session.session_id) : startChat.href },
        secondary: newChat,
      };
    case "AWAIT_NURSE":
      return {
        title: "Điều dưỡng đang xem hồ sơ của bạn",
        body: `${session ? reviewDetail(session) : "Đang chờ điều dưỡng nhận ca"}. Bạn sẽ nhận thông báo khi có kết quả; trong lúc chờ có thể nhắn cho điều dưỡng nếu có gì thay đổi.`,
        primary: { label: "Xem trạng thái", href: session ? sessionDetailHref(session) : "/triage-pilot/history" },
        secondary: newChat,
      };
    case "VIEW_RESULT":
      return {
        title: "Kết quả của bạn đã sẵn sàng",
        body: session?.decision_note
          ? "Điều dưỡng đã chốt mức ưu tiên và để lại lời dặn cho bạn."
          : "Điều dưỡng đã chốt mức ưu tiên cho lần trò chuyện vừa rồi.",
        primary: { label: "Xem kết quả", href: session ? sessionDetailHref(session) : "/triage-pilot/history" },
        secondary: newChat,
      };
    case "START_CHAT":
    default:
      return {
        title: "Bạn đang thấy không khỏe ở đâu?",
        body: "Kể cho trợ lý bằng lời của bạn. Trợ lý hỏi từng câu ngắn như một điều dưỡng, rồi chuyển bản tóm tắt để điều dưỡng xác nhận.",
        primary: startChat,
        secondary: { label: "Xem lại hồ sơ", href: "/profile/ehr" },
      };
  }
}

/** Chữ nhỏ dưới từng trạm của thanh hành trình trên màn "Hôm nay". */
export function homeStations(journey: HomeJourney, completeness: ProfileCompleteness): JourneyStation[] {
  const session = journey.session;
  const details: Record<JourneyStage, string> = {
    1: `Hồ sơ ${completeness.done}/${completeness.total} mục`,
    2: journey.focus === "CONTINUE_CHAT" ? "Đang trò chuyện dở" : "Kể bằng lời của bạn",
    3: session && journey.stage >= 3 ? reviewDetail(session) : "Điều dưỡng xem và chốt mức",
    4: journey.complete ? "Đã có lời dặn, xem lại bất cứ lúc nào" : "Lưu vào lịch sử để xem lại",
  };
  return journeyStations(journey.stage, details, journey.complete);
}
