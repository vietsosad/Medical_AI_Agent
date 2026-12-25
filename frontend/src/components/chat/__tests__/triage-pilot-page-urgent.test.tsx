import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ProfileReviewRequired, SimpleTriageApiError } from "@/services/simple-triage.service";
import { useTriageStore } from "@/store/useTriageStore";

const queries = vi.hoisted(() => ({
  useSimpleTriageSessionDetail: vi.fn(),
  useStartSimpleTriage: vi.fn(),
  useSubmitSimpleTriageChat: vi.fn(),
}));

const nav = vi.hoisted(() => ({ push: vi.fn(), search: "session_id=session-1" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: nav.push }),
  useSearchParams: () => new URLSearchParams(nav.search),
}));
vi.mock("@/queries/useSimpleTriageQueries", () => queries);

// Các thẻ phụ bên dưới kết quả tự gọi API riêng; ở đây chỉ kiểm tra khung trang.
vi.mock("@/components/profile/StickyProfileContextBar", () => ({ default: () => null }));
vi.mock("@/components/chat/NearbyFacilitiesCard", () => ({ NearbyFacilitiesCard: () => null }));
vi.mock("@/components/chat/SimpleCareTeamDock", () => ({ SimpleCareTeamDock: () => null }));
vi.mock("@/components/chat/SimplePilotSbarAccordion", () => ({ SimplePilotSbarAccordion: () => null }));
vi.mock("@/components/chat/SimpleMatchedProtocolsCard", () => ({ SimpleMatchedProtocolsCard: () => null }));
vi.mock("@/components/chat/SimplePilotNurseDecisionSummary", () => ({ SimplePilotNurseDecisionSummary: () => null }));
vi.mock("@/components/chat/SimplePilotProfileSelector", () => ({
  SimplePilotProfileSelector: ({ onProfileChosen }: { onProfileChosen: (id: string | null) => void }) => (
    <>
      <button type="button" onClick={() => onProfileChosen(null)}>Khám ẩn danh</button>
      <button type="button" onClick={() => onProfileChosen("family")}>Chọn mẹ</button>
    </>
  ),
}));

const { default: TriagePilotPage } = await import("@/app/(patient)/triage-pilot/page");

/**
 * Hai trạng thái mà người bệnh đang nguy kịch có thể gặp: dịch vụ tắt, và một
 * kết quả ESI 1. Ở cả hai, lối gọi 115 phải có mặt và màn hình không được nói
 * về cấu hình máy chủ.
 */

function completedSession(level: number) {
  return {
    data: {
      session_id: "session-1",
      status: "COMPLETED",
      matched_esi_levels: [level],
      final_esi: null,
      review_display_status: "PENDING",
      reviewer_name: null,
      reviewed_at: null,
      decision_note: null,
      profile_id: null,
      sbar: null,
      messages: [],
    },
    isError: false,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  };
}

function callLinks(): HTMLElement[] {
  return screen.queryAllByRole("link").filter((link) => link.getAttribute("href") === "tel:115");
}

beforeEach(() => {
  useTriageStore.setState({ hasConsented: true });
  queries.useStartSimpleTriage.mockReturnValue({ mutateAsync: vi.fn(), isPending: false });
  queries.useSubmitSimpleTriageChat.mockReturnValue({ mutateAsync: vi.fn(), isPending: false });
  vi.spyOn(window, "requestAnimationFrame").mockImplementation(() => 0);
});

afterEach(() => {
  Object.values(queries).forEach((hook) => hook.mockReset());
  nav.push.mockReset();
  nav.search = "session_id=session-1";
});

/** ADR-0002: câu trả lời khẩn khi máy chủ không lưu được lượt (cơ sở dữ liệu lỗi). */
const UNRECORDED_GUIDANCE =
  "Lưu ý an toàn: bạn có nhắc tới ngất hoặc bất tỉnh. Nếu tình trạng này đang hoặc vừa xảy ra, hãy gọi cấp cứu 115 " +
  "ngay, đừng chờ phản hồi trên ứng dụng. Hệ thống chưa xác nhận được việc chuyển ca của bạn tới nhân viên y tế.\n\n" +
  "Bạn có thể gửi lại tin nhắn khi kết nối ổn định.";

function unrecordedReply(sessionId: string | null) {
  return {
    session_id: sessionId,
    message: UNRECORDED_GUIDANCE,
    decision: { route: "GUARDRAIL", action: "RESPOND", status_v2: "ALERT", turn_recorded: false },
  };
}

function reviewError(changed: boolean) {
  return new ProfileReviewRequired({
    code: "PROFILE_REVIEW_REQUIRED",
    name: "Bà An",
    relationship: "PARENT",
    revision: (changed ? "b" : "a").repeat(64),
    changed,
    context: {
      age: 68, gender: "FEMALE", height_cm: 160, weight_kg: 64, blood_type: null, bmi: 25,
      allergies: ["Lạc"], chronic_conditions: ["Tăng huyết áp"], daily_medications: [changed ? "Thuốc mới" : "Thuốc cũ"],
    },
  });
}

describe("trang sàng lọc Triage Agent", () => {
  it("mở đúng hồ sơ và chỉ gửi lại lựa chọn cùng mã tin khi đã kiểm tra", async () => {
    nav.search = "";
    const mutateAsync = vi.fn().mockRejectedValueOnce(reviewError(false))
      .mockResolvedValueOnce({ session_id: "new-case", decision: {}, message: "Được rồi" });
    queries.useStartSimpleTriage.mockReturnValue({ mutateAsync });
    queries.useSimpleTriageSessionDetail.mockReturnValue({ data: undefined, isError: false, isLoading: false });
    const user = userEvent.setup();
    render(<TriagePilotPage />);
    await user.click(screen.getByRole("button", { name: "Chọn mẹ" }));
    await user.type(screen.getByRole("textbox"), "Đau họng");
    await user.click(screen.getByRole("button", { name: "Gửi câu trả lời" }));
    expect(await screen.findByText("Thuốc cũ")).toBeVisible();
    expect(screen.getByText("Bà An")).toBeVisible();
    expect(screen.getByRole("link", { name: /Cập nhật hồ sơ/ })).toHaveAttribute("href", "/profile/ehr?for=family");
    expect(nav.push).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Dùng hồ sơ và gửi" }));
    expect(mutateAsync.mock.calls[1][0]).toEqual({
      ...mutateAsync.mock.calls[0][0], profileReview: { revision: "a".repeat(64), action: "CONFIRM" },
    });
    expect(nav.push).toHaveBeenCalledWith("/triage-pilot?session_id=new-case");
  });

  it("cho xem bản mới trong phiên, bỏ qua và giữ nguyên tin nhắn khi gửi lại", async () => {
    const session = activeSession(undefined);
    queries.useSimpleTriageSessionDetail.mockReturnValue({
      ...session, data: { ...session.data, profile_id: "family", profile_review_action: "CONFIRM", turn_count: 1 },
    });
    const mutateAsync = vi.fn().mockRejectedValueOnce(reviewError(true))
      .mockResolvedValueOnce({ session_id: "session-1", decision: {}, message: "Được rồi" });
    queries.useSubmitSimpleTriageChat.mockReturnValue({ mutateAsync });
    const user = userEvent.setup();
    render(<TriagePilotPage />);
    await user.type(screen.getByRole("textbox"), "Từ hôm qua");
    await user.click(screen.getByRole("button", { name: "Gửi câu trả lời" }));
    expect(await screen.findByText("Hồ sơ vừa thay đổi")).toBeVisible();
    expect(screen.getByText("Thuốc mới")).toBeVisible();
    expect(screen.getByRole("textbox")).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "Bỏ qua và gửi" }));
    expect(mutateAsync.mock.calls[1][0]).toEqual({
      ...mutateAsync.mock.calls[0][0], profileReview: { revision: "b".repeat(64), action: "SKIP" },
    });
  });

  it("khi dịch vụ tắt: nói điều người bệnh làm được, không nói về cờ cấu hình", () => {
    queries.useSimpleTriageSessionDetail.mockReturnValue({
      data: undefined,
      isError: true,
      isLoading: false,
      error: new SimpleTriageApiError("UNAVAILABLE", "Dịch vụ sàng lọc AI tạm thời chưa hoạt động."),
      refetch: vi.fn(),
    });

    render(<TriagePilotPage />);

    expect(document.body).not.toHaveTextContent(/SIMPLE_AGENT_ENABLED|backend/i);
    expect(callLinks().length).toBeGreaterThan(0);
  });

  it("kết quả ESI 1: thẻ được thông báo và thanh đáy ghim nút gọi 115", () => {
    queries.useSimpleTriageSessionDetail.mockReturnValue(completedSession(1));

    render(<TriagePilotPage />);

    const result = screen.getByRole("alert");
    expect(within(result).getByRole("link", { name: /115/ })).toHaveAttribute("href", "tel:115");
    // Một nút trong thẻ, một nút ở thanh đáy luôn trong tầm mắt.
    expect(callLinks()).toHaveLength(2);
    // "Bắt đầu phiên mới" vẫn còn, chỉ lùi xuống làm lựa chọn phụ.
    expect(screen.getAllByRole("button", { name: /Bắt đầu phiên mới/ }).length).toBeGreaterThan(0);
  });

  it("kết quả ESI 4: không có nút gọi 115 nào được đẩy lên", () => {
    queries.useSimpleTriageSessionDetail.mockReturnValue(completedSession(4));

    render(<TriagePilotPage />);

    expect(callLinks()).toHaveLength(0);
  });

  it("phiên đang chạy có lượt bị sàng lọc cấp cứu gắn cờ: nút 115 ở ngay trên ô nhập, chat không bị khoá", () => {
    queries.useSimpleTriageSessionDetail.mockReturnValue(activeSession({
      rule_id: "SA_SCREEN_SYNCOPE_V1",
      kind: "EMERGENCY",
      label: "ngất hoặc bất tỉnh",
      trigger: "ngất xỉu",
    }));

    render(<TriagePilotPage />);

    expect(callLinks()).toHaveLength(1);
    // Cờ không khoá hội thoại: ô nhập vẫn còn để người bệnh tiếp tục kể.
    expect(screen.getByRole("textbox")).toBeInTheDocument();
  });

  it("lượt mở đầu khẩn chưa được lưu: hiện lời hướng dẫn 115, không chuyển trang, gửi lại cùng mã tin", async () => {
    nav.search = "";
    const mutateAsync = vi.fn().mockResolvedValue(unrecordedReply(null));
    queries.useStartSimpleTriage.mockReturnValue({ mutateAsync, isPending: false });
    queries.useSimpleTriageSessionDetail.mockReturnValue({
      data: undefined, isError: false, isLoading: false, error: null, refetch: vi.fn(),
    });
    const user = userEvent.setup();
    render(<TriagePilotPage />);

    await user.click(screen.getByRole("button", { name: "Khám ẩn danh" }));
    await user.type(screen.getByRole("textbox"), "con tôi ngất xỉu");
    await user.click(screen.getByRole("button", { name: "Gửi câu trả lời" }));

    const card = await screen.findByText("Hệ thống chưa ghi nhận được tin nhắn này");
    const alert = card.closest("[role='alert']") as HTMLElement;
    expect(alert).toHaveTextContent("gọi cấp cứu 115");
    expect(alert).toHaveTextContent("Bạn có thể gửi lại tin nhắn");
    expect(within(alert).getByRole("link", { name: /115/ })).toHaveAttribute("href", "tel:115");
    expect(nav.push).not.toHaveBeenCalled();

    await user.click(within(alert).getByRole("button", { name: "Gửi lại tin nhắn" }));
    expect(mutateAsync).toHaveBeenCalledTimes(2);
    expect(mutateAsync.mock.calls[1][0].clientMessageId).toBe(mutateAsync.mock.calls[0][0].clientMessageId);
  });

  it("lượt sau khẩn chưa được lưu: thẻ đỏ đọc thẳng câu trả lời của máy chủ thay vì thẻ lỗi thường", async () => {
    queries.useSimpleTriageSessionDetail.mockReturnValue(activeSession(undefined));
    const mutateAsync = vi.fn().mockResolvedValue(unrecordedReply("session-1"));
    queries.useSubmitSimpleTriageChat.mockReturnValue({ mutateAsync, isPending: false });
    const user = userEvent.setup();
    render(<TriagePilotPage />);

    await user.type(screen.getByRole("textbox"), "mẹ tôi vừa ngất");
    await user.click(screen.getByRole("button", { name: "Gửi câu trả lời" }));

    const card = await screen.findByText("Hệ thống chưa ghi nhận được tin nhắn này");
    expect(card.closest("[role='alert']")).toHaveTextContent("gọi cấp cứu 115");
    expect(screen.queryByText("Chưa gửi được tin nhắn")).not.toBeInTheDocument();
  });

  it("mất mạng: dải 115 hiện ngay trên ô nhập, có mạng lại thì rút đi", async () => {
    queries.useSimpleTriageSessionDetail.mockReturnValue(activeSession(undefined));
    const onLine = vi.spyOn(navigator, "onLine", "get");
    render(<TriagePilotPage />);
    expect(callLinks()).toHaveLength(0);

    onLine.mockReturnValue(false);
    act(() => void window.dispatchEvent(new Event("offline")));

    const strip = screen.getByText(/Mất kết nối mạng/).closest("[role='alert']") as HTMLElement;
    expect(within(strip).getByRole("link", { name: /115/ })).toHaveAttribute("href", "tel:115");
    expect(screen.getByRole("textbox")).toBeInTheDocument();

    onLine.mockReturnValue(true);
    act(() => void window.dispatchEvent(new Event("online")));
    await waitFor(() => expect(screen.queryByText(/Mất kết nối mạng/)).not.toBeInTheDocument());
  });

  it("phiên đang chạy không có cờ: không đẩy nút 115 lên", () => {
    queries.useSimpleTriageSessionDetail.mockReturnValue(activeSession(undefined));

    render(<TriagePilotPage />);

    expect(callLinks()).toHaveLength(0);
  });
});

function activeSession(safetyAlert: Record<string, string> | undefined) {
  const session = completedSession(1);
  return {
    ...session,
    data: {
      ...session.data,
      status: "ACTIVE",
      matched_esi_levels: [],
      messages: [
        {
          turn_index: 0,
          sender: "AGENT",
          content: "Lưu ý an toàn: bạn có nhắc tới ngất hoặc bất tỉnh.",
          route: "TRIAGE",
          action: "ASK_NEXT",
          question_target_id: null,
          decision_snapshot: safetyAlert ? { safety_alert: safetyAlert } : {},
          created_at: "2026-10-27T08:00:00Z",
        },
      ],
    },
  };
}
