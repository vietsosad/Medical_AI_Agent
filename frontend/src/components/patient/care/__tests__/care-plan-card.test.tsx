import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/services/simple-triage.service", () => ({ simpleTriageService: { downloadPdf: vi.fn() } }));

const { CarePlanCard } = await import("@/components/patient/care/CarePlanCard");
const { useCarePlanStore } = await import("@/store/useCarePlanStore");

beforeEach(() => {
  useCarePlanStore.setState({ checked: {} });
});

describe("CarePlanCard", () => {
  it("lays out where to go, what to bring and what to say, for the nurse's level", () => {
    render(<CarePlanCard sessionId="case-0000abcd" finalEsi={3} medications={["Amlodipin 5mg"]} />);

    expect(screen.getByRole("heading", { name: "Kế hoạch của bạn" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Đến cơ sở y tế sớm" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cơ sở y tế gần bạn" })).toHaveAttribute("href", "#co-so-gan-ban");
    expect(screen.getByText("Amlodipin 5mg")).toBeInTheDocument();
    expect(screen.getByText("0000ABCD")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Gọi 115 hoặc đến cấp cứu ngay nếu" })).toBeInTheDocument();
    // Không có nút gọi 115 riêng: thẻ kết quả đã lo việc đó.
    expect(screen.queryByRole("link", { name: /115/ })).not.toBeInTheDocument();
  });

  it("remembers ticks per case", async () => {
    const user = userEvent.setup();
    render(<CarePlanCard sessionId="case-1" finalEsi={4} />);

    expect(screen.getByText("0/5 đã chuẩn bị")).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: /Thẻ bảo hiểm y tế/ }));

    expect(screen.getByText("1/5 đã chuẩn bị")).toBeInTheDocument();
    expect(useCarePlanStore.getState().checked["case-1"]).toEqual(["insurance"]);
    expect(screen.queryByRole("link", { name: "Cơ sở y tế gần bạn" })).not.toBeInTheDocument();
  });
});
