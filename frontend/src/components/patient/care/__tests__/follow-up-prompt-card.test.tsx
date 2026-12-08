import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MotionGlobalConfig } from "framer-motion";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import type { SimpleFollowUpOutcomeDTO } from "@/types/simple-follow-up";
import type { SimpleTriageSessionSummaryDTO } from "@/types/simple-triage";

const queries = vi.hoisted(() => ({
  useSimpleFollowUps: vi.fn(),
  useSubmitSimpleFollowUp: vi.fn(),
}));
vi.mock("@/queries/useSimpleTriageQueries", () => queries);

const { FollowUpPromptCard, followUpHref } = await import("@/components/patient/care/FollowUpPromptCard");

const NOW = Date.parse("2026-12-07T10:00:00Z");

const session = {
  session_id: "case-1",
  initial_message: "Sốt cao 3 ngày",
  reviewed_at: "2026-12-05T08:00:00Z",
  follow_up_open: true,
  follow_up_closes_at: "2026-12-19T08:00:00Z",
  follow_up_count: 0,
  last_follow_up_at: null,
} as unknown as SimpleTriageSessionSummaryDTO;

function outcome(status: "BETTER" | "SOUGHT_CARE", care_setting: "CLINIC" | null = null): SimpleFollowUpOutcomeDTO {
  return {
    follow_up: {
      id: "fu-1",
      session_id: "case-1",
      status,
      care_setting,
      note: null,
      flagged: false,
      safety_label: null,
      created_at: "2026-12-07T10:00:00Z",
    },
    replayed: false,
    next_step: "CONTINUE_PLAN",
    safety_alert: null,
    safety_message: null,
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
  queries.useSimpleFollowUps.mockReturnValue({ data: { follow_ups: [] }, isLoading: false });
  queries.useSubmitSimpleFollowUp.mockReturnValue({ mutateAsync, isPending: false, isError: false });
});

describe("FollowUpPromptCard", () => {
  it("sends 'better' in one tap and thanks the patient in place", async () => {
    const user = userEvent.setup();
    const onAnswered = vi.fn();
    mutateAsync.mockResolvedValue(outcome("BETTER"));
    render(<FollowUpPromptCard session={session} now={NOW} onAnswered={onAnswered} />);

    expect(screen.getByText("Ngày 3/14")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Đỡ hơn/ }));

    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ status: "BETTER", care_setting: null, note: null }),
    );
    expect(await screen.findByText("Đã ghi “Đỡ hơn”")).toBeInTheDocument();
    expect(onAnswered).toHaveBeenCalledWith("case-1");
    expect(screen.getByRole("link", { name: "Thêm ghi chú" })).toHaveAttribute("href", followUpHref("case-1"));
  });

  it("never sends 'worse' from home: it leads to the case to write the new state down", async () => {
    const user = userEvent.setup();
    render(<FollowUpPromptCard session={session} now={NOW} />);

    await user.click(screen.getByRole("button", { name: /Nặng hơn/ }));

    expect(mutateAsync).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Ghi lại tình trạng" })).toHaveAttribute(
      "href",
      followUpHref("case-1", "WORSE"),
    );
    await user.click(screen.getByRole("button", { name: "Chọn lại" }));
    expect(screen.getByRole("button", { name: /Vẫn như cũ/ })).toBeInTheDocument();
  });

  it("asks where the patient went before sending 'sought care'", async () => {
    const user = userEvent.setup();
    mutateAsync.mockResolvedValue(outcome("SOUGHT_CARE", "CLINIC"));
    render(<FollowUpPromptCard session={session} now={NOW} />);

    await user.click(screen.getByRole("button", { name: /Đã đi khám/ }));
    expect(mutateAsync).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Phòng khám" }));

    expect(mutateAsync).toHaveBeenCalledWith(expect.objectContaining({ status: "SOUGHT_CARE", care_setting: "CLINIC" }));
    expect(await screen.findByText("Đã ghi “Đã đi khám · Phòng khám”")).toBeInTheDocument();
  });

  it("keeps the same idempotency key when a one-tap send is retried", async () => {
    const user = userEvent.setup();
    mutateAsync.mockRejectedValueOnce(new Error("mạng")).mockResolvedValueOnce(outcome("BETTER"));
    render(<FollowUpPromptCard session={session} now={NOW} />);

    await user.click(screen.getByRole("button", { name: /Đỡ hơn/ }));
    await user.click(screen.getByRole("button", { name: /Đỡ hơn/ }));

    const [first, second] = mutateAsync.mock.calls.map(([body]) => body.client_message_id);
    expect(first).toBeTruthy();
    expect(second).toBe(first);
  });
});
