import type { Metadata } from "next";

import { MedicalIdView } from "@/components/patient/medical-id/MedicalIdView";

export const metadata: Metadata = {
  title: "Thẻ y tế khẩn cấp | AI Triage",
  description: "Dị ứng, bệnh nền, thuốc đang dùng, nhóm máu và người thân: đưa cho nhân viên y tế khi cấp cứu hoặc in ra.",
};

export default function MedicalIdPage() {
  return <MedicalIdView />;
}
