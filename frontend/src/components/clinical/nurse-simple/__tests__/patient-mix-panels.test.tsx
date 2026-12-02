import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { dailyRows, esiTotals, PatientMixSection } from "@/components/clinical/nurse-simple/dashboard/PatientMixPanels";
import type { SimplePatientMixDTO } from "@/types/simple-nurse";

function mix(overrides: Partial<SimplePatientMixDTO> = {}): SimplePatientMixDTO {
  return {
    sessions: 5,
    accounts: 3,
    profiles: 4,
    narrator: { self_reported: 2, on_behalf: 2, unlinked: 1 },
    daily_esi: [
      {
        date: "2026-11-30",
        counts: [
          { key: "1", count: 1 },
          { key: "2", count: 0 },
          { key: "3", count: 2 },
          { key: "4", count: 0 },
          { key: "5", count: 0 },
          { key: "INSUFFICIENT", count: 1 },
        ],
      },
      { date: "2026-12-01", counts: [{ key: "2", count: 1 }] },
    ],
    age_bands: [
      { key: "0-4", min_age: 0, max_age: 4, male: 1, female: 0, unspecified: 0 },
      { key: "65-79", min_age: 65, max_age: 79, male: 0, female: 2, unspecified: 1 },
      { key: "80+", min_age: 80, max_age: null, male: 0, female: 0, unspecified: 0 },
    ],
    age_unknown: 0,
    sessions_with_concepts: 4,
    top_concepts: [
      { concept_id: "C_CHEST_PAIN", concept_ids: ["C_CHEST_PAIN"], label: "Đau ngực", count: 3 },
      { concept_id: "C_FEVER", concept_ids: ["C_FEVER"], label: "Sốt", count: 1 },
    ],
    ...overrides,
  };
}

describe("quy mô người bệnh", () => {
  it("mỗi ngày đủ sáu mức kể cả mức máy chủ bỏ sót, và tổng của ngày", () => {
    const rows = dailyRows(mix());
    expect(rows[0].total).toBe(4);
    expect(rows[1].counts).toEqual({ "1": 0, "2": 1, "3": 0, "4": 0, "5": 0, INSUFFICIENT: 0 });
    expect(esiTotals(rows)).toEqual({ "1": 1, "2": 1, "3": 2, "4": 0, "5": 0, INSUFFICIENT: 1 });
  });

  it("nêu con số quy mô, tách phiên ESI 1-2, và gọi đúng là mức AI đề xuất", () => {
    render(<PatientMixSection mix={mix()} windowDays={14} />);

    expect(screen.getByRole("heading", { name: "Quy mô người bệnh" })).toBeInTheDocument();
    expect(screen.getByText("phiên AI đề xuất ESI 1–2")).toBeInTheDocument();
    expect(screen.getByText(/chưa phải mức điều dưỡng chốt/)).toBeInTheDocument();
    expect(
      screen.getByRole("listitem", { name: "Ngày 30/11: 4 phiên, ESI 1 1, ESI 3 2, Chưa đủ dữ liệu 1" }),
    ).toBeInTheDocument();
  });

  it("tháp tuổi có bảng đọc được, triệu chứng nêu tỉ lệ trên đúng mẫu số", () => {
    render(<PatientMixSection mix={mix()} windowDays={14} />);

    expect(screen.getByRole("table", { name: "Số người bệnh theo dải tuổi và giới" })).toBeInTheDocument();
    expect(screen.getByRole("rowheader", { name: "Từ 80 tuổi" })).toBeInTheDocument();
    expect(screen.getByText("Đau ngực")).toBeInTheDocument();
    expect(screen.getByText("(75%)")).toBeInTheDocument();
  });

  it("chưa có phiên nào thì nói thẳng, không vẽ khung rỗng", () => {
    render(
      <PatientMixSection
        mix={mix({
          sessions: 0,
          profiles: 0,
          accounts: 0,
          daily_esi: [],
          top_concepts: [],
          sessions_with_concepts: 0,
          age_bands: [],
        })}
        windowDays={7}
      />,
    );

    expect(screen.getByText("Chưa có phiên nào kết thúc trong 7 ngày qua.")).toBeInTheDocument();
    expect(screen.getByText(/Chưa có phiên nào gắn thẻ hồ sơ/)).toBeInTheDocument();
  });
});
