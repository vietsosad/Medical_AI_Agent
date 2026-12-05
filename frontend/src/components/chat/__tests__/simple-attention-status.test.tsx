import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { SimpleAttentionStatus } from "@/components/chat/SimpleAttentionStatus";

describe("SimpleAttentionStatus: người bệnh biết cảnh báo của mình đang ở đâu", () => {
  it("quá hạn mà chưa ai nhận: hướng dẫn gọi 115 / tới cơ sở gần nhất, đọc ngay", () => {
    render(<SimpleAttentionStatus acknowledgedAt={null} escalationDue />);

    const alert = screen.getByRole("alert");
    expect(alert).toHaveAttribute("aria-live", "assertive");
    expect(alert).toHaveTextContent("Chưa có điều dưỡng nhận cảnh báo của bạn.");
    expect(alert).toHaveTextContent("gọi 115 hoặc đến cơ sở y tế gần nhất");
    expect(within(alert).getByRole("link", { name: "Gọi Tổng đài Cấp cứu Quốc gia 115" })).toHaveAttribute(
      "href",
      "tel:115",
    );
  });

  it("đã có người nhận: báo yên tâm, không còn là cảnh báo khẩn", () => {
    render(<SimpleAttentionStatus acknowledgedAt="2026-12-05T08:17:00Z" escalationDue={false} />);

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/Điều dưỡng đã nhận cảnh báo lúc/);
  });

  it("đang chờ nhận: vẫn có nút 115, vì chờ người xem không phải lý do để chần chừ", () => {
    render(<SimpleAttentionStatus acknowledgedAt={null} escalationDue={false} />);

    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("Đã báo điều dưỡng trực, đang chờ nhận.");
    expect(within(status).getByRole("link", { name: "Gọi Tổng đài Cấp cứu Quốc gia 115" })).toBeInTheDocument();
  });

  it("không lặp nút 115 khi màn đã có sẵn một nút ngay bên cạnh", () => {
    render(<SimpleAttentionStatus acknowledgedAt={null} escalationDue hideCallLink />);

    expect(screen.getByRole("alert")).toHaveTextContent("gọi 115");
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});
