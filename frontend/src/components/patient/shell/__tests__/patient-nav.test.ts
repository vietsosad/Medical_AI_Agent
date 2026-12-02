import { describe, expect, it, vi } from "vitest";

import { activeBottomNavHref } from "@/components/shared/PatientBottomNav";
import { isPatientRoute, PATIENT_HOME_HREF, patientNavItems } from "@/components/patient/shell/patient-nav";

vi.mock("@/lib/agent-mode", () => ({
  triageStartHref: () => "/triage-pilot",
  triageHistoryListHref: () => "/triage-pilot/history",
}));

describe("điều hướng của người bệnh", () => {
  it("bốn mục theo đúng thứ tự hành trình", () => {
    expect(patientNavItems().map((item) => item.label)).toEqual(["Hôm nay", "Hồ sơ", "Sàng lọc", "Lịch sử"]);
    expect(patientNavItems()[0].href).toBe(PATIENT_HOME_HREF);
  });

  it("nhận ra tuyến của người bệnh theo cả đoạn đường dẫn, không theo chuỗi con", () => {
    expect(isPatientRoute("/home")).toBe(true);
    expect(isPatientRoute("/triage-pilot/history/session-1")).toBe(true);
    expect(isPatientRoute("/profile/ehr")).toBe(true);
    expect(isPatientRoute("/")).toBe(false);
    expect(isPatientRoute("/clinical/dashboard-pilot")).toBe(false);
    expect(isPatientRoute("/profiles")).toBe(false);
    expect(isPatientRoute("/homepage")).toBe(false);
  });

  it("ở trang lịch sử chỉ 'Lịch sử' sáng, không sáng lây 'Sàng lọc'", () => {
    const items = patientNavItems();
    expect(activeBottomNavHref("/triage-pilot/history", items)).toBe("/triage-pilot/history");
    expect(activeBottomNavHref("/triage-pilot", items)).toBe("/triage-pilot");
    expect(activeBottomNavHref("/home", items)).toBe("/home");
  });
});
