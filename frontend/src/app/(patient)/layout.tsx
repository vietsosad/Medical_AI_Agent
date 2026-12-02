import React, { Suspense } from "react";
import { PatientRoleGuard } from "@/components/auth/patient-role-guard";
import { PatientRealtimeNotification } from "@/components/chat/PatientRealtimeNotification";
import { PatientShell } from "@/components/patient/shell/PatientShell";

interface PatientLayoutProps {
  children: React.ReactNode;
}

/**
 * ============================================================================
 * [PATIENT PORTAL LAYOUT & RBAC SHIELD]
 * ============================================================================
 * Người bệnh có không gian riêng (PatientShell), không dùng thanh điều hướng
 * chung của trang chủ: thanh bên trên máy tính, thanh trên gọn và thanh đáy trên
 * điện thoại. ClinicalNavbar tự ẩn trên các tuyến này (xem patient-nav).
 *
 * Vỏ nằm trong PatientRoleGuard để chỉ hiện khi đã qua kiểm tra quyền.
 */
export default function PatientLayout({ children }: PatientLayoutProps) {
  return (
    <PatientRoleGuard>
      <Suspense fallback={null}>
        <PatientRealtimeNotification />
      </Suspense>
      <PatientShell>{children}</PatientShell>
    </PatientRoleGuard>
  );
}
