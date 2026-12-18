import type { SimpleSafetyAlertDTO } from "@/types/simple-triage";

/**
 * Shared DTOs for the simple_agent care-team chat pilot -- used by both the
 * patient side (`/api/v1/simple-triage/chat/{id}/*`) and the nurse side
 * (`/api/v1/nurse-simple/cases/{id}/*`). Both routers return the exact same
 * message shape, so one type/schema pair covers both.
 */

export interface SimpleCareTeamMessageDTO {
  id: string;
  sender: "patient" | "staff";
  content: string;
  created_at: string;
  read_at: string | null;
}

/** Patient-side thread response (`unread_from_staff`). */
export interface SimpleCareTeamThreadDTO {
  session_id: string;
  unread_from_staff: number;
  messages: SimpleCareTeamMessageDTO[];
}

/** Patient-side send/mark-read response (no message list). */
export interface SimpleStaffConversationDTO {
  session_id: string;
  /** Null when a flagged message could not be delivered (plan P0-05). */
  unread_from_staff: number | null;
  /** Emergency screen hit on the message, with its fixed guidance. */
  safety_alert?: SimpleSafetyAlertDTO | null;
  safety_message?: string | null;
  /** False: the message was not stored -- the guidance still applies. */
  message_recorded?: boolean;
  handoff_confirmed?: boolean;
}

/** Nurse-side thread response (`unread_count` = unread from the patient). */
export interface SimpleCaseMessagesDTO {
  session_id: string;
  unread_count: number;
  messages: SimpleCareTeamMessageDTO[];
}
