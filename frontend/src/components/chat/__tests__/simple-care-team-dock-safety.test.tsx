import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { SimpleStaffConversationDTO } from "@/types/simple-care-team";

const queries = vi.hoisted(() => ({
  useSimpleCareTeamThread: vi.fn(),
  useSendSimpleMessageToStaff: vi.fn(),
  useMarkSimpleStaffMessagesRead: vi.fn(),
  useSimpleCareTeamRealtime: vi.fn(),
}));
vi.mock("@/queries/useSimpleTriageQueries", () => queries);

const { SimpleCareTeamDock } = await import("@/components/chat/SimpleCareTeamDock");

type SendOptions = { onSuccess?: (result: SimpleStaffConversationDTO) => void };

const GUIDANCE =
  "Lưu ý an toàn: bạn có nhắc tới co giật. Nếu tình trạng này đang hoặc vừa xảy ra, hãy gọi cấp cứu 115 ngay, " +
  "đừng chờ phản hồi trên ứng dụng.";

function replyWith(result: SimpleStaffConversationDTO) {
  const mutate = vi.fn((_vars: { content: string; clientMessageId: string }, options: SendOptions) =>
    options.onSuccess?.(result),
  );
  queries.useSendSimpleMessageToStaff.mockReturnValue({ mutate, isPending: false, isError: false, error: null });
  return mutate;
}

async function send(text: string) {
  const user = userEvent.setup();
  render(<SimpleCareTeamDock sessionId="session-1" initialOpen />);
  const input = screen.getByRole("textbox", { name: "Nhắn cho nhân viên y tế" });
  await user.type(input, text);
  await user.click(screen.getByRole("button", { name: "Gửi tin nhắn cho nhân viên y tế" }));
  return input;
}

beforeEach(() => {
  queries.useSimpleCareTeamThread.mockReturnValue({
    data: { session_id: "session-1", unread_from_staff: 0, messages: [] },
    isLoading: false,
  });
  queries.useMarkSimpleStaffMessagesRead.mockReturnValue({ mutate: vi.fn() });
});

afterEach(() => Object.values(queries).forEach((hook) => hook.mockReset()));

describe("nhắn nhân viên y tế: tin có dấu hiệu nguy kịch (P0-05)", () => {
  it("tin đã tới: hiện lời dặn an toàn và nút gọi 115, xoá bản nháp", async () => {
    replyWith({
      session_id: "session-1",
      unread_from_staff: 0,
      safety_alert: { rule_id: "SA_SCREEN_SEIZURE_V1", kind: "EMERGENCY", label: "co giật", trigger: "co giật" },
      safety_message: `${GUIDANCE} Ca của bạn đã được đánh dấu để nhân viên y tế xem trước.`,
      message_recorded: true,
      handoff_confirmed: true,
    });

    const input = await send("Con tôi đang co giật");

    const notice = screen.getByRole("alert");
    expect(notice).toHaveTextContent("Đã gửi tin cho nhân viên y tế");
    expect(notice).toHaveTextContent("gọi cấp cứu 115 ngay");
    expect(within(notice).getByRole("link", { name: /115/ })).toHaveAttribute("href", "tel:115");
    expect(input).toHaveValue("");
  });

  it("tin không tới được: nói thật là chưa tới, vẫn có 115, giữ bản nháp để gửi lại", async () => {
    replyWith({
      session_id: "session-1",
      unread_from_staff: null,
      safety_alert: { rule_id: "SA_SCREEN_SEIZURE_V1", kind: "EMERGENCY", label: "co giật", trigger: "co giật" },
      safety_message: `${GUIDANCE} Hệ thống chưa xác nhận được việc chuyển ca của bạn tới nhân viên y tế.`,
      message_recorded: false,
      handoff_confirmed: false,
    });

    const input = await send("Con tôi đang co giật");

    const notice = screen.getByRole("alert");
    expect(notice).toHaveTextContent("Tin chưa tới được nhân viên y tế");
    expect(notice).not.toHaveTextContent("Đã gửi tin");
    expect(within(notice).getByRole("link", { name: /115/ })).toHaveAttribute("href", "tel:115");
    expect(input).toHaveValue("Con tôi đang co giật");
  });

  it("tin bình thường: không hiện cảnh báo nào", async () => {
    replyWith({ session_id: "session-1", unread_from_staff: 0, safety_alert: null, safety_message: null });

    await send("Cho tôi hỏi giờ khám");

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
