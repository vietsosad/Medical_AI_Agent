import type { Metadata } from "next";

import { EmergencyExit } from "@/components/patient/wayfinding/EmergencyExit";

export const metadata: Metadata = {
  title: "Lối cấp cứu | AI Triage",
  description: "Có dấu hiệu nguy hiểm: gọi 115 ngay, việc cần làm trong lúc chờ và đường tới bệnh viện có cấp cứu.",
};

export default function EmergencyExitPage() {
  return <EmergencyExit />;
}
