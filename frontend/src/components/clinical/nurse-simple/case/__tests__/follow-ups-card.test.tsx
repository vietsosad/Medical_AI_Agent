import { render, screen } from "@testing-library/react";
import { MotionGlobalConfig } from "framer-motion";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { FollowUpsCard } from "@/components/clinical/nurse-simple/case/FollowUpsCard";
import type { SimpleFollowUpDTO } from "@/types/simple-follow-up";

beforeAll(() => {
  MotionGlobalConfig.skipAnimations = true;
});
afterAll(() => {
  MotionGlobalConfig.skipAnimations = false;
});

function followUp(overrides: Partial<SimpleFollowUpDTO>): SimpleFollowUpDTO {
  return {
    id: "fu-1",
    session_id: "case-1",
    status: "SAME",
    care_setting: null,
    note: null,
    flagged: false,
    safety_label: null,
    created_at: "2026-12-06T21:00:00Z",
    ...overrides,
  };
}

describe("FollowUpsCard", () => {
  it("charts the window and marks only check-ins that arrive while the case is open as new", () => {
    const older = followUp({ id: "fu-1" });
    const { rerender } = render(
      <FollowUpsCard followUps={[older]} closesAt="2026-12-19T08:00:00Z" windowDays={14} />,
    );
    expect(screen.getByRole("img", { name: /Diễn biến 1 lượt trong 14 ngày/ })).toBeInTheDocument();
    expect(screen.queryByText("MỚI")).not.toBeInTheDocument();

    const flagged = followUp({
      id: "fu-2",
      status: "WORSE",
      note: "Tối nay mẹ tôi co giật",
      flagged: true,
      safety_label: "co giật",
      created_at: "2026-12-07T15:54:00Z",
    });
    rerender(<FollowUpsCard followUps={[flagged, older]} closesAt="2026-12-19T08:00:00Z" windowDays={14} />);

    expect(screen.getByText("MỚI")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /1 lượt có dấu hiệu nguy hiểm/ })).toBeInTheDocument();
    expect(screen.getByText(/1 lượt có dấu hiệu nguy hiểm trong ghi chú/)).toBeInTheDocument();
  });

  it("renders nothing until the patient has checked in", () => {
    const { container } = render(<FollowUpsCard followUps={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});
