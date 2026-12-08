/**
 * "Theo dõi sau kết quả": lượt người bệnh cập nhật tình trạng sau khi điều
 * dưỡng đã chốt ca (`/api/v1/simple-triage/sessions/{id}/follow-ups`). Một lượt
 * không bao giờ đổi mức ESI đã chốt và không mở lại ca; ghi chú đi qua bộ
 * sàng lọc cấp cứu tất định ở máy chủ trước khi lưu.
 */

export type FollowUpStatus = "BETTER" | "SAME" | "WORSE" | "SOUGHT_CARE";
export type FollowUpCareSetting = "CLINIC" | "EMERGENCY" | "ADMITTED";
/** Việc nên làm sau lượt này, do máy chủ quyết định (follow_ups.next_step_for). */
export type FollowUpNextStep = "EMERGENCY" | "RETRIAGE" | "CONTINUE_PLAN";

export interface SimpleFollowUpDTO {
  id: string;
  session_id: string;
  status: FollowUpStatus;
  care_setting: FollowUpCareSetting | null;
  note: string | null;
  /** Ghi chú trúng bộ sàng lọc cấp cứu. */
  flagged: boolean;
  safety_label: string | null;
  created_at: string;
}

export interface SimpleFollowUpListDTO {
  session_id: string;
  /** Ca còn nhận cập nhật lúc này (đã chốt, trong cửa sổ, chưa quá số lượt). */
  open: boolean;
  closes_at: string | null;
  window_days: number;
  follow_ups: SimpleFollowUpDTO[];
}

export interface SimpleFollowUpOutcomeDTO {
  follow_up: SimpleFollowUpDTO;
  replayed: boolean;
  next_step: FollowUpNextStep;
  safety_alert: { rule_id: string; kind: "EMERGENCY" | "SELF_HARM"; label: string } | null;
  /** Câu hướng dẫn cố định đã duyệt khi trúng sàng lọc, không do model sinh. */
  safety_message: string | null;
}

export interface SubmitFollowUpRequestDTO {
  status: FollowUpStatus;
  care_setting?: FollowUpCareSetting | null;
  note?: string | null;
  client_message_id: string;
}
