import type { Metadata } from "next";

import { PatientHome } from "@/components/patient/home/PatientHome";

export const metadata: Metadata = {
  title: "Hôm nay | AI Triage",
  description: "Hành trình chăm sóc của bạn: hồ sơ sức khỏe, trò chuyện với trợ lý sàng lọc, điều dưỡng thẩm định và kết quả.",
};

export default function PatientHomePage() {
  return <PatientHome />;
}
