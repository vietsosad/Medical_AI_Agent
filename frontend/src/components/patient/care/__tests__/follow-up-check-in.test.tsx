import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MotionGlobalConfig } from "framer-motion";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import type { SimpleFollowUpListDTO, SimpleFollowUpOutcomeDTO } from "@/types/simple-follow-up";

const queries = vi.hoisted(() => ({
  useSimpleFollowUps: vi.fn(),
  useSubmitSimpleFollowUp: vi.fn(),
}));
vi.mock("@/queries/useSimpleTriageQueries", () => queries);

const { FollowUpCheckIn, retriageHref } = await import("@/components/patient/care/FollowUpCheckIn");

function list(overrides: Partial<SimpleFollowUpListDTO> = {}): SimpleFollowUpListDTO {
  return {
    session_id: "case-1",
    open: true,
    closes_at: "2026-12-19T08:00:00Z",
    window_days: 14,
    follow_ups: [],
    ...overrides,
  };
}

function outcome(overrides: Partial<SimpleFollowUpOutcomeDTO> = {}): SimpleFollowUpOutcomeDTO {
  return {
    follow_up: {
      id: "fu-1",
      session_id: "case-1",
      status: "WORSE",
      care_setting: null,
      note: "đau nhiều hơn",
      flagged: false,
      safety_label: null,
      created_at: "2026-12-07T10:00:00Z",
    },
    replayed: false,
    next_step: "RETRIAGE",
    safety_alert: null,
    safety_message: null,
    ...overrides,
  };
}

let mutateAsync: ReturnType<typeof vi.fn>;

beforeAll(() => {
  MotionGlobalConfig.skipAnimations = true;
});
afterAll(() => {
  MotionGlobalConfig.skipAnimations = false;
});

beforeEach(() => {
  mutateAsync = vi.fn();
  queries.useSimpleFollowUps.mockReturnValue({ data: list(), isLoading: false, isError: false, refetch: vi.fn() });
  queries.useSubmitSimpleFollowUp.mockReturnValue({ mutateAsync, isPending: false, isError: false, error: null });
});

describe("FollowUpCheckIn", () => {
  it("preselects the answer the patient tapped on the home screen", () => {
    render(<FollowUpCheckIn sessionId="case-1" profileId={null} initialStatus="WORSE" />);
    expect(screen.getByRole("radio", { name: "Nặng hơn" })).toBeChecked();
  });

  it("asks where the patient went only when they sought care", async () => {
    const user = userEvent.setup();
    render(<FollowUpCheckIn sessionId="case-1" profileId={null} />);
    expect(screen.queryByRole("radio", { name: "Khoa cấp cứu" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: "Đã đi khám" }));
    await user.click(screen.getByRole("radio", { name: "Khoa cấp cứu" }));
    mutateAsync.mockResolvedValue(outcome({ next_step: "CONTINUE_PLAN" }));
    await user.click(screen.getByRole("button", { name: "Gửi cập nhật" }));

    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ status: "SOUGHT_CARE", care_setting: "EMERGENCY", note: null }),
    );
    expect(await screen.findByText(/Tiếp tục theo kế hoạch/)).toBeInTheDocument();
  });

  it("routes worse symptoms to a new triage with the note as a draft", async () => {
    const user = userEvent.setup();
    mutateAsync.mockResolvedValue(outcome());
    render(<FollowUpCheckIn sessionId="case-1" profileId="profile-9" initialStatus="WORSE" />);

    await user.type(screen.getByLabelText("Ghi chú thêm (không bắt buộc)"), "đau nhiều hơn");
    await user.click(screen.getByRole("button", { name: "Gửi cập nhật" }));

    const link = await screen.findByRole("link", { name: "Sàng lọc lại" });
    expect(link).toHaveAttribute("href", retriageHref("đau nhiều hơn", "profile-9"));
    expect(screen.queryByRole("link", { name: /115/ })).not.toBeInTheDocument();
  });

  it("shows the fixed 115 guidance as an alert when the note hits the emergency screen", async () => {
    const user = userEvent.setup();
    mutateAsync.mockResolvedValue(
      outcome({
        next_step: "EMERGENCY",
        safety_alert: { rule_id: "SA_SCREEN_SEIZURE_V1", kind: "EMERGENCY", label: "co giật" },
        safety_message: "Lưu ý an toàn: bạn có nhắc tới co giật. Đừng chờ điều dưỡng trả lời.",
      }),
    );
    render(<FollowUpCheckIn sessionId="case-1" profileId={null} />);
    await user.click(screen.getByRole("button", { name: "Gửi cập nhật" }));

    const alert = await screen.findByRole("alert");
    // Lớp phủ đã có tiêu đề "Lưu ý an toàn": câu của máy chủ không lặp lại tiền tố.
    expect(within(alert).getByText(/^Bạn có nhắc tới co giật/)).toBeInTheDocument();
    expect(within(alert).queryByText(/Lưu ý an toàn:/)).not.toBeInTheDocument();
    expect(within(alert).getByRole("link", { name: "Gọi Tổng đài Cấp cứu Quốc gia 115" })).toHaveAttribute(
      "href",
      "tel:115",
    );
  });

  it("folds the 115 takeover into an in-page panel once the patient says they are safe", async () => {
    const user = userEvent.setup();
    mutateAsync.mockResolvedValue(
      outcome({
        next_step: "EMERGENCY",
        safety_alert: { rule_id: "SA_SCREEN_SEIZURE_V1", kind: "EMERGENCY", label: "co giật" },
        safety_message: "Lưu ý an toàn: bạn có nhắc tới co giật.",
      }),
    );
    render(<FollowUpCheckIn sessionId="case-1" profileId={null} />);
    await user.click(screen.getByRole("button", { name: "Gửi cập nhật" }));

    const takeover = await screen.findByRole("alert");
    expect(within(takeover).getByRole("link", { name: "Gọi Tổng đài Cấp cứu Quốc gia 115" })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Tôi đã an toàn" }));

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    // Nút gọi vẫn ở lại trong khối kết quả.
    expect(screen.getByRole("link", { name: "Gọi Tổng đài Cấp cứu Quốc gia 115" })).toHaveAttribute("href", "tel:115");
  });

  it("reuses the same idempotency key when a failed send is retried", async () => {
    const user = userEvent.setup();
    mutateAsync.mockRejectedValueOnce(new Error("mạng")).mockResolvedValueOnce(outcome({ next_step: "CONTINUE_PLAN" }));
    render(<FollowUpCheckIn sessionId="case-1" profileId={null} />);

    await user.click(screen.getByRole("button", { name: "Gửi cập nhật" }));
    await user.click(screen.getByRole("button", { name: "Gửi cập nhật" }));

    const [first, second] = mutateAsync.mock.calls.map(([body]) => body.client_message_id);
    expect(first).toBeTruthy();
    expect(second).toBe(first);
  });

  it("hides the form once the window has closed but keeps the history", () => {
    queries.useSimpleFollowUps.mockReturnValue({
      data: list({
        open: false,
        follow_ups: [
          {
            id: "fu-old",
            session_id: "case-1",
            status: "WORSE",
            care_setting: null,
            note: "co giật",
            flagged: true,
            safety_label: "co giật",
            created_at: "2026-12-01T08:00:00Z",
          },
        ],
      }),
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    });
    render(<FollowUpCheckIn sessionId="case-1" profileId={null} />);

    expect(screen.queryByRole("button", { name: "Gửi cập nhật" })).not.toBeInTheDocument();
    expect(screen.getByText(/đã hết thời gian theo dõi/)).toBeInTheDocument();
    expect(screen.getByText("Có dấu hiệu cần chú ý: co giật")).toBeInTheDocument();
  });
});

describe("retriageHref", () => {
  it("drafts the note, or a neutral sentence, and opens the right profile", () => {
    const neutral = new URL(retriageHref("  ", null), "http://app.local");
    expect(neutral.pathname).toBe("/triage-pilot");
    expect(neutral.searchParams.get("draft")).toBe("Tình trạng của tôi nặng hơn so với lần khai báo trước.");
    expect(neutral.searchParams.has("for")).toBe(false);

    const withNote = new URL(retriageHref("sốt lại", "p1"), "http://app.local");
    expect(withNote.searchParams.get("draft")).toBe("sốt lại");
    expect(withNote.searchParams.get("for")).toBe("p1");
  });
});
