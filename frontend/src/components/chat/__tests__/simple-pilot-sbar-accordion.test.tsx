import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SimplePilotSbarAccordion } from "@/components/chat/SimplePilotSbarAccordion";
import type { SimpleAgentSbarDTO } from "@/types/simple-nurse";

vi.mock("@/services/simple-triage.service", () => ({ simpleTriageService: { downloadPdf: vi.fn() } }));
vi.mock("sonner", () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));

function sbar(version: number): SimpleAgentSbarDTO {
  return {
    situation: "Đau bụng âm ỉ.",
    background: "Đau bụng: có.",
    assessment: "AI đề xuất ESI 4.",
    recommendation: "Chờ điều dưỡng.",
    record: {
      source: "DECISION_RECORD",
      version,
      recorded_at: "2026-12-24T08:00:00",
      release_id: "simple-corpus-1",
      verification: "VERIFIED",
      note: "",
    },
    citations: [
      {
        atom_id: "atom:one-resource",
        decision_point: "D_RESOURCE_PREDICTION",
        criteria_text: "Abdominal pain expected to need one resource.",
        status: "SATISFIED",
        satisfied_requirements: [
          { fact_target_id: "pain", name: "Mức độ đau", operator: "GTE", expected_value: 4, actual_value: 5 },
          {
            fact_target_id: "count",
            name: "Số lượng nguồn lực dự kiến",
            operator: "EQ",
            expected_value: 1,
            actual_value: 1,
            origin: "STAFF_ENTRY",
          },
        ],
      },
    ],
  };
}

describe("phiếu SBAR phía người bệnh", () => {
  it("chỉ gán cho người bệnh điều họ đã nói", () => {
    render(<SimplePilotSbarAccordion sbar={sbar(2)} sessionId="session-1" />);

    const [reported, entered] = screen.getAllByRole("listitem");
    expect(reported).toHaveTextContent("Mức độ đau ≥ 4 — bạn báo cáo: 5");
    expect(entered).toHaveTextContent("Số lượng nguồn lực dự kiến = 1 — nhân viên y tế nhập: 1");
  });

  it.each([
    [1, "Phiếu được lưu nguyên từ lúc kết thúc sàng lọc, không tự thay đổi về sau"],
    [2, "Phiếu được lưu khi nhân viên y tế bổ sung thông tin cho ca, không tự thay đổi về sau"],
  ])("bản ghi %i nói đúng phiếu được lưu lúc nào", (version, text) => {
    render(<SimplePilotSbarAccordion sbar={sbar(version)} sessionId="session-1" />);

    expect(screen.getByText(text)).toBeInTheDocument();
  });
});
