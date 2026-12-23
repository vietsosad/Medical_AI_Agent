"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useForm, type FieldErrors } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import * as z from "zod";
import { toast } from "sonner";
import { useReducedMotion } from "framer-motion";
import { Info } from "lucide-react";

import { AuthDivider, AuthSubmitButton, AuthSwitchLine, OAuthButtons } from "@/components/auth/auth-actions";
import { AuthField, AuthFormAlert, AuthInput, PasswordInput } from "@/components/auth/auth-fields";
import { AuthHeading } from "@/components/auth/auth-heading";
import { textLinkClass } from "@/components/auth/auth-styles";
import { cn } from "@/lib/utils";
import { authService, type AuthResponseDTO } from "@/services/auth.service";

import { DemoAccountPicker } from "./DemoAccountPicker";
import { isDemoLoginEnabled, type DemoAccount } from "./demo-accounts";
import { SIDE_COPY, type LoginSide } from "./login-roles";

const loginSchema = z.object({
  email: z
    .string()
    .min(1, "Vui lòng nhập địa chỉ Email.")
    .email("Địa chỉ Email không đúng định dạng."),
  password: z
    .string()
    .min(8, "Mật khẩu bảo mật bắt buộc có độ dài tối thiểu 8 ký tự."),
});

type LoginFormValues = z.infer<typeof loginSchema>;

/*
 * Phía nhân viên đổi màu nhấn sang lam trời. Chỉ đè các lớp màu; viền đỏ của
 * ô đang lỗi vẫn giữ nguyên vì lớp đè chỉ gắn vào ô hợp lệ.
 */
const STAFF_FIELD_CLASS =
  "caret-sky-700 focus-visible:border-sky-700 focus-visible:inset-ring-sky-700 focus-visible:ring-sky-700/20 dark:focus-visible:border-sky-400";
const STAFF_SUBMIT_CLASS =
  "bg-sky-700 text-white shadow-[0_10px_24px_-12px_rgb(3_105_161/0.7)] hover:bg-sky-800 focus-visible:outline-sky-600";
const STAFF_LINK_CLASS =
  "text-sky-700 hover:text-sky-800 focus-visible:outline-sky-600 dark:text-sky-300 dark:hover:text-sky-200";

/** Rung nhẹ ô vừa lỗi (thuộc ngoại lệ chuyển động đã duyệt của màn này). */
const SHAKE: Keyframe[] = [
  { transform: "none" },
  { transform: "translateX(-6px)" },
  { transform: "translateX(6px)" },
  { transform: "translateX(-6px)" },
  { transform: "translateX(6px)" },
  { transform: "none" },
];

interface LoginFormProps {
  side: LoginSide;
  /** Máy chủ đã nhận mật khẩu. Màn cha lo lời chào, lưu phiên và chuyển trang. */
  onSignedIn: (session: AuthResponseDTO) => void;
  /** Đã đăng nhập xong, đang chuyển trang: khoá mọi thao tác. */
  locked?: boolean;
  /** Đã điền sẵn một tài khoản dùng thử: màn cha chuyển sang phía của nó. */
  onSideChange?: (side: LoginSide) => void;
}

/**
 * Một cổng đăng nhập cho mọi vai trò. `side` chỉ đổi lời lẽ và màu: cùng một
 * lệnh gọi `authService.login`, và trang đích luôn theo vai trò trong tài
 * khoản.
 */
export function LoginForm({ side, onSignedIn, locked = false, onSideChange }: LoginFormProps) {
  const copy = SIDE_COPY[side];
  const staff = side === "staff";
  const reduceMotion = useReducedMotion() ?? false;
  const [showPassword, setShowPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const busy = isSubmitting || locked;

  // Quay lại từ trang đồng ý của Google/GitHub bằng nút Back: trình duyệt khôi
  // phục trang từ bộ nhớ đệm, nên phải tự mở khoá biểu mẫu.
  useEffect(() => {
    const resetOAuthNavigationState = () => {
      setIsSubmitting(false);
      toast.dismiss("oauth-load");
    };

    window.addEventListener("pageshow", resetOAuthNavigationState);
    return () => {
      window.removeEventListener("pageshow", resetOAuthNavigationState);
    };
  }, []);

  const {
    register,
    handleSubmit,
    setValue,
    formState: { errors },
  } = useForm<LoginFormValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  });

  const fillDemoAccount = (account: DemoAccount) => {
    setErrorMessage(null);
    setValue("email", account.email, { shouldValidate: true, shouldDirty: true });
    setValue("password", account.password, { shouldValidate: true, shouldDirty: true });
    onSideChange?.(account.side);
  };

  const onSubmit = async (data: LoginFormValues) => {
    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const res = await authService.login(data);
      onSignedIn(res);
    } catch (error) {
      console.error("Authentication Error:", error);
      const msg = error instanceof Error ? error.message : "Đăng nhập thất bại. Vui lòng kiểm tra lại tài khoản.";
      setErrorMessage(msg);
      toast.error(msg);
    } finally {
      setIsSubmitting(false);
    }
  };

  const onInvalid = (fieldErrors: FieldErrors<LoginFormValues>) => {
    const inputId = fieldErrors.email ? "email-input" : "password-input";
    const target = document.getElementById(inputId)?.closest<HTMLElement>("[data-login-field]");
    if (!target || reduceMotion || typeof target.animate !== "function") return;
    target.animate(SHAKE, { duration: 420, easing: "ease-out" });
  };

  const handleOAuthLogin = async (provider: "Google" | "GitHub") => {
    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      toast.loading(`Đang chuyển sang ${provider} để xác thực...`, { id: "oauth-load" });
      const targetProvider = provider.toLowerCase() as "google" | "github";
      const res = await authService.getOAuthUrl(targetProvider);
      toast.dismiss("oauth-load");
      if (res.url) {
        window.location.assign(res.url);
        setIsSubmitting(false);
      } else {
        throw new Error("Không nhận được URL xác thực từ máy chủ.");
      }
    } catch (error) {
      toast.dismiss("oauth-load");
      const msg = error instanceof Error ? error.message : `Không thể kết nối sang cổng ${provider}.`;
      console.error("OAuth Init Error:", error);
      setErrorMessage(msg);
      toast.error(msg);
      setIsSubmitting(false);
    }
  };

  return (
    <div className="flex w-full flex-col">
      {/* Đổi phía thì tiêu đề nổi lên lại: dấu hiệu rõ nhất rằng màn đã đổi. */}
      <AuthHeading
        key={side}
        className="login-rise mt-8"
        style={{ animationDelay: "100ms" }}
        title={copy.title}
        description={copy.description}
      />

      {isDemoLoginEnabled() ? (
        <DemoAccountPicker
          className="login-rise mt-6"
          onPick={fillDemoAccount}
          disabled={busy}
        />
      ) : null}

      {/* noValidate: lỗi định dạng email hiện bằng câu tiếng Việt ngay dưới ô
          (theo đúng schema ở trên) thay vì bong bóng mặc định của trình duyệt. */}
      <form
        onSubmit={handleSubmit(onSubmit, onInvalid)}
        noValidate
        className="login-rise mt-6 flex flex-col"
        style={{ animationDelay: "180ms" }}
      >
        <div className="flex flex-col gap-4">
          <div data-login-field="email">
            <AuthField id="email-input" label={copy.emailLabel} error={errors.email?.message}>
              <AuthInput
                id="email-input"
                type="email"
                inputMode="email"
                autoComplete="email"
                placeholder={copy.emailPlaceholder}
                disabled={busy}
                invalid={Boolean(errors.email)}
                className={staff && !errors.email ? STAFF_FIELD_CLASS : undefined}
                {...register("email")}
              />
            </AuthField>
          </div>

          <div data-login-field="password">
            <AuthField
              id="password-input"
              label="Mật khẩu"
              error={errors.password?.message}
              aside={
                <Link
                  href="/auth/forgot-password"
                  className={cn(
                    textLinkClass,
                    "relative text-sm after:absolute after:-inset-x-2 after:-inset-y-3 after:content-['']",
                    staff && STAFF_LINK_CLASS,
                  )}
                >
                  Quên mật khẩu?
                </Link>
              }
            >
              <PasswordInput
                id="password-input"
                autoComplete="current-password"
                visible={showPassword}
                onToggleVisibility={() => setShowPassword(!showPassword)}
                disabled={busy}
                invalid={Boolean(errors.password)}
                className={staff && !errors.password ? STAFF_FIELD_CLASS : undefined}
                {...register("password")}
              />
            </AuthField>
          </div>
        </div>

        {/* Lỗi do máy chủ trả về (sai mật khẩu, chưa xác minh OTP, mất kết nối) */}
        <AuthFormAlert message={errorMessage} />

        <AuthSubmitButton
          className={cn("mt-6", staff && STAFF_SUBMIT_CLASS)}
          pending={isSubmitting}
          pendingLabel={copy.pending}
          disabled={locked}
        >
          {copy.submit}
        </AuthSubmitButton>
      </form>

      {/* Đăng nhập qua nhà cung cấp -- dùng đúng logo thương hiệu (provider-marks). */}
      <div className="login-rise" style={{ animationDelay: "260ms" }}>
        <AuthDivider />
        <OAuthButtons disabled={busy} onSelect={handleOAuthLogin} />
      </div>

      {staff ? (
        <p
          className="login-rise mt-6 flex items-start gap-2 rounded-xl border border-sky-200 bg-sky-50 p-4 text-sm leading-relaxed text-sky-900 dark:border-sky-900/60 dark:bg-sky-950/40 dark:text-sky-100"
          style={{ animationDelay: "320ms" }}
        >
          <span className="flex h-6 shrink-0 items-center">
            <Info className="size-4 text-sky-700 dark:text-sky-300" aria-hidden="true" />
          </span>
          <span>
            Tài khoản nhân viên do quản trị viên cơ sở cấp, không tự đăng ký. Google hoặc GitHub chỉ mở
            đúng tài khoản trùng email công việc đã được cấp; email khác sẽ tạo một tài khoản bệnh nhân mới.
          </span>
        </p>
      ) : (
        <AuthSwitchLine
          className="login-rise"
          style={{ animationDelay: "320ms" }}
          prompt="Chưa có tài khoản?"
          href="/auth/register"
          action="Đăng ký"
        />
      )}
    </div>
  );
}
