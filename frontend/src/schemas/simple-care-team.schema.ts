import { z } from "zod";

import { simpleSafetyAlertSchema } from "./simple-triage.schema";

export const simpleCareTeamMessageSchema = z.object({
  id: z.string(),
  sender: z.enum(["patient", "staff"]),
  content: z.string(),
  created_at: z.string(),
  read_at: z.string().nullable(),
});

export const simpleCareTeamThreadSchema = z.object({
  session_id: z.string(),
  unread_from_staff: z.number(),
  messages: z.array(simpleCareTeamMessageSchema),
});

export const simpleStaffConversationSchema = z.object({
  session_id: z.string(),
  // Null when a flagged message could not be delivered (plan P0-05).
  unread_from_staff: z.number().nullable(),
  // A message to staff passes the same emergency screen as a chat turn: a
  // hit comes back with the fixed guidance, delivered or not.
  safety_alert: simpleSafetyAlertSchema.nullable().optional(),
  safety_message: z.string().nullable().optional(),
  message_recorded: z.boolean().optional(),
  handoff_confirmed: z.boolean().optional(),
});

export const simpleCaseMessagesSchema = z.object({
  session_id: z.string(),
  unread_count: z.number(),
  messages: z.array(simpleCareTeamMessageSchema),
});
