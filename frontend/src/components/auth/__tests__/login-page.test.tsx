import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import LoginPage from "@/app/auth/login/page";
import { getHomeRouteForRole } from "@/lib/auth-routing";
import { authService, type AuthResponseDTO } from "@/services/auth.service";
import { useAuthStore } from "@/store/useAuthStore";

const replace = vi.fn();
const prefetch = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, prefetch }),
  usePathname: () => "/auth/login",
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn(), loading: vi.fn(), dismiss: vi.fn() },
}));

vi.mock("@/services/auth.service", () => ({
  authService: { login: vi.fn(), getOAuthUrl: vi.fn() },
}));

const session = (role: AuthResponseDTO["user"]["role"]): AuthResponseDTO => ({
  access_token: "access-token-value",
  refresh_token: "refresh-token-value",
  token_type: "Bearer",
  expires_in: 3600,
  user: { id: "user-1", name: "Người Bệnh", email: "patient@example.com", role },
});

const signOut = () =>
  useAuthStore.setState({ user: null, isAuthenticated: false, isLoading: false });

async function fillAndSubmit(email: string, password: string) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email"), email);
  await user.type(screen.getByLabelText("Mật khẩu"), password);
  await user.click(screen.getByRole("button", { name: "Đăng nhập" }));
}

// Màn "Đăng nhập thành công" được giữ khoảng 1 giây trước khi chuyển trang.
const AFTER_WELCOME = { timeout: 3000 };

const stage = () => screen.getByRole("region", { name: "Hai phía của một ca sàng lọc" });

describe("login screen", () => {
  beforeEach(() => {
    replace.mockClear();
    prefetch.mockClear();
    vi.mocked(authService.login).mockReset();
    vi.mocked(authService.getOAuthUrl).mockReset();
    vi.mocked(toast.error).mockClear();
    signOut();
  });

  afterEach(() => {
    signOut();
    window.history.replaceState(null, "", "/");
  });

  it("shows the sign-in board: greeting, labelled fields and every way out", () => {
    render(<LoginPage />);

    expect(screen.getByRole("heading", { level: 1, name: "Chào mừng bạn trở lại" })).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveAttribute("type", "email");
    expect(screen.getByLabelText("Mật khẩu")).toHaveAttribute("type", "password");
    expect(screen.getByRole("link", { name: "Quên mật khẩu?" })).toHaveAttribute(
      "href",
      "/auth/forgot-password",
    );
    expect(screen.getByRole("link", { name: "Đăng ký" })).toHaveAttribute("href", "/auth/register");
    expect(screen.getByRole("button", { name: "Tiếp tục với Google" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tiếp tục với GitHub" })).toBeInTheDocument();
  });

  it("reveals and hides the password through a labelled toggle", async () => {
    const user = userEvent.setup();
    render(<LoginPage />);
    const password = screen.getByLabelText("Mật khẩu");

    await user.click(screen.getByRole("button", { name: "Hiện mật khẩu" }));
    expect(password).toHaveAttribute("type", "text");

    await user.click(screen.getByRole("button", { name: "Ẩn mật khẩu" }));
    expect(password).toHaveAttribute("type", "password");
  });

  it("announces validation errors under their own field and never calls the server", async () => {
    const user = userEvent.setup();
    render(<LoginPage />);

    await user.click(screen.getByRole("button", { name: "Đăng nhập" }));

    const emailError = await screen.findByText("Vui lòng nhập địa chỉ Email.");
    expect(emailError.closest("[aria-live]")).toHaveAttribute("aria-live", "polite");
    expect(screen.getByLabelText("Email")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Email")).toHaveAccessibleDescription("Vui lòng nhập địa chỉ Email.");
    expect(
      screen.getByText("Mật khẩu bảo mật bắt buộc có độ dài tối thiểu 8 ký tự."),
    ).toBeInTheDocument();
    expect(authService.login).not.toHaveBeenCalled();
  });

  it("sends exactly the typed credentials, stores the session and routes a patient home", async () => {
    vi.mocked(authService.login).mockResolvedValue(session("PATIENT"));
    render(<LoginPage />);

    await fillAndSubmit("patient@example.com", "matkhau123");

    // Người bệnh vào thẳng màn "Hôm nay", không quay lại trang giới thiệu.
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/home"), AFTER_WELCOME);
    expect(authService.login).toHaveBeenCalledWith({
      email: "patient@example.com",
      password: "matkhau123",
    });
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
    expect(document.body.textContent).not.toContain("access-token-value");
    expect(document.body.textContent).not.toContain("refresh-token-value");
  });

  it("routes clinical staff to their own workspace", async () => {
    vi.mocked(authService.login).mockResolvedValue(session("CLINICAL_NURSE"));
    render(<LoginPage />);

    await fillAndSubmit("nurse@example.com", "matkhau123");

    await waitFor(
      () => expect(replace).toHaveBeenCalledWith(getHomeRouteForRole("CLINICAL_NURSE")),
      AFTER_WELCOME,
    );
  });

  it("keeps a one-tap 115 call beside the form, no sign-in needed", () => {
    render(<LoginPage />);

    const strip = screen.getByRole("complementary", { name: "Cấp cứu" });
    expect(within(strip).getByRole("link", { name: "Gọi cấp cứu 115" })).toHaveAttribute(
      "href",
      "tel:115",
    );
  });

  it("switches to the staff side: own wording, no self sign-up, the OAuth caveat spelled out", async () => {
    const user = userEvent.setup();
    render(<LoginPage />);

    expect(screen.getByRole("button", { name: "Bệnh nhân" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Nhân viên y tế" }));

    expect(screen.getByRole("button", { name: "Nhân viên y tế" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("heading", { level: 1, name: "Vào ca trực" })).toBeInTheDocument();
    expect(screen.getByLabelText("Email công việc")).toHaveAttribute("type", "email");
    expect(screen.getByRole("button", { name: "Vào ca trực" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Đăng ký" })).not.toBeInTheDocument();
    expect(screen.getByText(/do quản trị viên cơ sở cấp, không tự đăng ký/)).toBeInTheDocument();
    expect(screen.getByText(/email khác sẽ tạo một tài khoản bệnh nhân mới/)).toBeInTheDocument();
    // Lối khôi phục mật khẩu và đăng nhập qua nhà cung cấp vẫn còn.
    expect(screen.getByRole("link", { name: "Quên mật khẩu?" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tiếp tục với Google" })).toBeInTheDocument();
  });

  it("keeps whatever was typed when the side changes", async () => {
    const user = userEvent.setup();
    render(<LoginPage />);

    await user.type(screen.getByLabelText("Email"), "nurse@example.com");
    await user.click(screen.getByRole("button", { name: "Nhân viên y tế" }));

    expect(screen.getByLabelText("Email công việc")).toHaveValue("nurse@example.com");
  });

  it("opens straight on the staff side from ?role=staff", () => {
    window.history.replaceState(null, "", "/auth/login?role=staff");
    render(<LoginPage />);

    expect(screen.getByRole("button", { name: "Nhân viên y tế" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("heading", { level: 1, name: "Vào ca trực" })).toBeInTheDocument();
  });

  it("hides the off-screen half of the stage from assistive tech", async () => {
    const user = userEvent.setup();
    render(<LoginPage />);

    expect(within(stage()).getByRole("heading", { level: 2, name: /Kể bằng lời của bạn/ })).toBeInTheDocument();
    expect(within(stage()).queryByRole("heading", { level: 2, name: /Ca khẩn lên đầu/ })).not.toBeInTheDocument();

    // Mép hé của phía kia cũng là một lối chuyển.
    await user.click(
      within(stage()).getByRole("button", { name: "Chuyển sang đăng nhập cho nhân viên y tế" }),
    );

    expect(within(stage()).getByRole("heading", { level: 2, name: /Ca khẩn lên đầu/ })).toBeInTheDocument();
    expect(within(stage()).queryByRole("heading", { level: 2, name: /Kể bằng lời của bạn/ })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Vào ca trực" })).toBeInTheDocument();
  });

  it("greets by the account's real role, not the chosen tab, then routes there", async () => {
    vi.mocked(authService.login).mockResolvedValue(session("CLINICAL_NURSE"));
    render(<LoginPage />);

    // Điều dưỡng đăng nhập nhầm ở tab "Bệnh nhân".
    await fillAndSubmit("nurse@example.com", "matkhau123");

    const greeting = await screen.findByRole("heading", { level: 2, name: "Đăng nhập thành công" });
    expect(greeting.closest('[role="status"]')).toHaveTextContent("Đang mở hàng đợi điều phối…");
    expect(prefetch).toHaveBeenCalledWith(getHomeRouteForRole("CLINICAL_NURSE"));

    await waitFor(
      () => expect(replace).toHaveBeenCalledWith(getHomeRouteForRole("CLINICAL_NURSE")),
      AFTER_WELCOME,
    );
    expect(useAuthStore.getState().user?.role).toBe("CLINICAL_NURSE");
  });

  it("shows the server's reason in an alert when sign-in is refused", async () => {
    const reason = "Thông tin tài khoản Email hoặc mật khẩu không chính xác.";
    vi.mocked(authService.login).mockRejectedValue(new Error(reason));
    vi.spyOn(console, "error").mockImplementation(() => {});
    render(<LoginPage />);

    await fillAndSubmit("patient@example.com", "saimatkhau1");

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(reason));
    expect(toast.error).toHaveBeenCalledWith(reason);
    expect(replace).not.toHaveBeenCalled();
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
  });

  it("starts Google sign-in at the URL the server hands back", async () => {
    vi.mocked(authService.getOAuthUrl).mockResolvedValue({ url: "#google-consent", provider: "google" });
    const user = userEvent.setup();
    render(<LoginPage />);

    await user.click(screen.getByRole("button", { name: "Tiếp tục với Google" }));

    await waitFor(() => expect(window.location.hash).toBe("#google-consent"));
    expect(authService.getOAuthUrl).toHaveBeenCalledWith("google");
  });

  describe("demo accounts", () => {
    afterEach(() => {
      vi.unstubAllEnvs();
    });

    it("stays hidden unless the deployment turns the demo on", () => {
      render(<LoginPage />);

      expect(screen.queryByRole("region", { name: "Tài khoản dùng thử" })).not.toBeInTheDocument();
    });

    it("fills the patient account; signing in still takes the user's own click", async () => {
      vi.stubEnv("NEXT_PUBLIC_DEMO_LOGIN", "YES");
      vi.mocked(authService.login).mockResolvedValue(session("PATIENT"));
      const user = userEvent.setup();
      render(<LoginPage />);

      await user.click(screen.getByRole("button", { name: "Điền sẵn tài khoản bệnh nhân dùng thử" }));

      expect(screen.getByLabelText("Email")).toHaveValue("demo.patient@ai20k.local");
      expect(screen.getByLabelText("Mật khẩu")).toHaveValue("DemoPatient123!");
      expect(authService.login).not.toHaveBeenCalled();

      await user.click(screen.getByRole("button", { name: "Đăng nhập" }));
      await waitFor(() =>
        expect(authService.login).toHaveBeenCalledWith({
          email: "demo.patient@ai20k.local",
          password: "DemoPatient123!",
        }),
      );
    });

    it("fills the nurse account and moves to the staff side", async () => {
      vi.stubEnv("NEXT_PUBLIC_DEMO_LOGIN", "YES");
      const user = userEvent.setup();
      render(<LoginPage />);

      await user.click(screen.getByRole("button", { name: "Điền sẵn tài khoản điều dưỡng dùng thử" }));

      expect(screen.getByRole("button", { name: "Nhân viên y tế" })).toHaveAttribute("aria-pressed", "true");
      expect(screen.getByLabelText("Email công việc")).toHaveValue("demo.nurse@ai20k.local");
      expect(screen.getByLabelText("Mật khẩu")).toHaveValue("DemoNurse123!");
    });
  });
});
