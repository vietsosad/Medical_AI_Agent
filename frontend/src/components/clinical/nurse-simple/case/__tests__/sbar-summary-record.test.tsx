import { render, screen } from "@testing-library/react";
import { MotionGlobalConfig } from "framer-motion";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { SbarSummary } from "@/components/clinical/nurse-simple/case/SbarSummary";
import { simpleAgentSbarSchema } from "@/schemas/simple-nurse.schema";
import type { SimpleAgentSbarDTO, SimpleAgentSbarRecordDTO } from "@/types/simple-nurse";

beforeAll(() => {
  MotionGlobalConfig.skipAnimations = true;
});
afterAll(() => {
  MotionGlobalConfig.skipAnimations = false;
});

function sbar(record: SimpleAgentSbarRecordDTO | null | undefined): SimpleAgentSbarDTO {
  return {
    situation: "Người được đánh giá: chính người dùng (tự khai).",
    background: "Người dùng cho biết: nhịp thở 26.",
    assessment: "AI đề xuất ESI 2, chờ điều dưỡng thẩm định.",
    recommendation: "Đề nghị điều dưỡng trực tiếp nhận ca ngay.",
    citations: [],
    record,
  };
}

const VERIFIED: SimpleAgentSbarRecordDTO = {
  source: "DECISION_RECORD",
  version: 1,
  recorded_at: "2026-12-18T01:00:00",
  release_id: "simple-corpus-81fab0d75ee0",
  verification: "VERIFIED",
  note: "Bản ghi lúc AI kết luận (phiên bản 1, 08 giờ 00 ngày 18/12/2026), theo bộ tiêu chí simple-corpus-81fab0d75ee0; căn cứ đã được kiểm chứng.",
};

const LEGACY: SimpleAgentSbarRecordDTO = {
  source: "NO_RECORD",
  version: null,
  recorded_at: null,
  release_id: null,
  verification: "UNVERIFIED",
  note: "Chưa xác minh: ca kết thúc khi chưa có bản ghi căn cứ của từng ca, hoặc bản ghi không còn nguyên vẹn.",
};

describe("SbarSummary record note (plan P0-07)", () => {
  it("states that the handoff is the verified record of the conclusion", () => {
    render(<SbarSummary sbar={sbar(VERIFIED)} />);

    const note = screen.getByText(/căn cứ đã được kiểm chứng/);
    expect(note.closest("p")).toHaveAttribute("data-record-source", "DECISION_RECORD");
    expect(note.closest("p")?.className).not.toMatch(/amber/);
  });

  it("marks a case without a record as unverified, so it is not read as a grounded proposal", () => {
    render(<SbarSummary sbar={sbar(LEGACY)} />);

    const note = screen.getByText(/^Chưa xác minh/);
    expect(note.closest("p")).toHaveAttribute("data-record-source", "NO_RECORD");
    expect(note.closest("p")?.className).toMatch(/amber/);
  });

  it("shows no record line for a backend that does not send one", () => {
    render(<SbarSummary sbar={sbar(undefined)} />);

    expect(document.querySelector("[data-record-source]")).toBeNull();
  });

  it("keeps the record when the API response is parsed", () => {
    const parsed = simpleAgentSbarSchema.parse({ ...sbar(LEGACY), kind: "UNVERIFIED_PROPOSAL" });

    expect(parsed.record?.note).toBe(LEGACY.note);
  });
});
