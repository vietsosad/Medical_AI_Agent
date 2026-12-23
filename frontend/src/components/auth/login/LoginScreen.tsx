"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useReducedMotion } from "framer-motion";
import { ShieldCheck } from "lucide-react";

import { AuthEmergencyStrip } from "@/components/auth/auth-emergency-strip";
import { GuestGuard } from "@/components/auth/guest-guard";
import { useLocationSearch } from "@/components/auth/use-location-search";
import { getHomeRouteForRole } from "@/lib/auth-routing";
import { cn } from "@/lib/utils";
import type { AuthResponseDTO } from "@/services/auth.service";
import { useAuthStore } from "@/store/useAuthStore";

import { CareRelayStage } from "./CareRelayStage";
import { LoginForm } from "./LoginForm";
import { LoginSuccessOverlay } from "./LoginSuccessOverlay";
import { RoleSwitch } from "./RoleSwitch";
import {
  SIDE_ACCENT,
  SIDE_SWITCH_MS,
  WELCOME_HOLD_MS,
  sideFromSearch,
  welcomeKindForRole,
  type LoginSide,
  type WelcomeKind,
} from "./login-roles";

/**
 * Màn đăng nhập "Hai phía của một ca".
 *
 * - Dưới xl: một cột -- sân khấu thấp, thẻ biểu mẫu, rồi dòng miễn trừ và
 *   dải gọi 115 (như các màn xác thực khác).
 * - Từ xl: sân khấu chiếm phần lớn bề ngang, thẻ biểu mẫu 480 px bên phải
 *   trải hai hàng; dòng miễn trừ và dải 115 nằm ngay dưới sân khấu, nên vẫn
 *   thấy được trên màn 900 px mà không phải cuộn.
 *
 * Phía mở đầu lấy từ `?role=staff` (màn chặn quyền của khu lâm sàng dẫn về
 * đây). Chuyển cảnh chỉ bật sau lần chọn đầu tiên của người dùng, nên mở thẳng
 * phía nhân viên không làm camera lia lúc tải trang.
 *
 * `GuestGuard` chỉ bọc công tắc vai trò và biểu mẫu: sân khấu và lớp phủ
 * "Đăng nhập thành công" vẫn ở yên khi phiên được lưu và trang đang chuyển.
 */
export function LoginScreen() {
  const router = useRouter();
  const loginSuccess = useAuthStore((state) => state.loginSuccess);
  const reduceMotion = useReducedMotion() ?? false;
  const search = useLocationSearch();

  const [chosenSide, setChosenSide] = useState<LoginSide | null>(null);
  const [switching, setSwitching] = useState(false);
  const [welcome, setWelcome] = useState<WelcomeKind | null>(null);
  const switchTimer = useRef<number | undefined>(undefined);
  const holdTimer = useRef<number | undefined>(undefined);

  const side = chosenSide ?? sideFromSearch(search);

  useEffect(
    () => () => {
      window.clearTimeout(switchTimer.current);
      window.clearTimeout(holdTimer.current);
    },
    [],
  );

  const selectSide = (next: LoginSide) => {
    if (next === side || welcome !== null) return;
    setChosenSide(next);
    if (reduceMotion) return;
    setSwitching(true);
    window.clearTimeout(switchTimer.current);
    switchTimer.current = window.setTimeout(() => setSwitching(false), SIDE_SWITCH_MS);
  };

  const handleSignedIn = (session: AuthResponseDTO) => {
    const destination = getHomeRouteForRole(session.user.role);
    setWelcome(welcomeKindForRole(session.user.role));
    router.prefetch(destination);

    const finish = () => {
      // Lưu User và Tokens vào Zustand Store + Cookie, rồi vào trang của vai trò.
      loginSuccess(session.user, session.access_token, session.refresh_token);
      router.replace(destination);
    };

    if (reduceMotion) {
      finish();
      return;
    }
    holdTimer.current = window.setTimeout(finish, WELCOME_HOLD_MS);
  };

  return (
    <div className="flex flex-1 justify-center px-4 py-6 sm:px-6 sm:py-8 xl:px-10 xl:py-6">
      <div className="grid w-full max-w-lg grid-cols-1 content-start gap-6 xl:max-w-[90rem] xl:grid-cols-[minmax(0,1fr)_minmax(0,30rem)] xl:grid-rows-[auto_1fr] xl:items-start xl:gap-x-8 xl:gap-y-4">
        <div className="login-rise xl:col-start-1 xl:row-start-1" style={{ animationDuration: "500ms" }}>
          <CareRelayStage
            side={side}
            switching={switching}
            animate={chosenSide !== null}
            welcome={welcome}
            onSelectSide={selectSide}
          />
        </div>

        <div
          className="login-rise relative overflow-hidden rounded-3xl border border-border bg-card p-6 shadow-[0_24px_60px_-36px_rgb(15_23_42/0.4)] sm:p-8 xl:col-start-2 xl:row-span-2 xl:row-start-1"
          style={{ animationDelay: "80ms" }}
        >
          {switching ? (
            <span
              aria-hidden="true"
              className={cn("login-relay absolute left-0 top-0 h-1 w-2/5 rounded-full", SIDE_ACCENT[side].fill)}
            />
          ) : null}

          <GuestGuard>
            <RoleSwitch side={side} onSelect={selectSide} disabled={welcome !== null} />
            <LoginForm
              side={side}
              onSignedIn={handleSignedIn}
              locked={welcome !== null}
              onSideChange={selectSide}
            />
          </GuestGuard>

          {welcome ? <LoginSuccessOverlay kind={welcome} /> : null}
        </div>

        <div className="flex flex-col gap-4 xl:col-start-1 xl:row-start-2 xl:flex-row xl:items-center xl:gap-6">
          <p className="flex items-center justify-center gap-2 text-center text-sm text-muted-foreground xl:min-w-0 xl:flex-1 xl:justify-start xl:text-left">
            <ShieldCheck className="size-4 shrink-0" aria-hidden="true" />
            Hỗ trợ sàng lọc, không thay thế chẩn đoán của bác sĩ.
          </p>
          <AuthEmergencyStrip className="xl:shrink-0" />
        </div>
      </div>
    </div>
  );
}
