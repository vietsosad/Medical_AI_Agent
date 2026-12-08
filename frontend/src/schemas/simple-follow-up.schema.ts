import { z } from "zod";

import type { SimpleFollowUpDTO, SimpleFollowUpListDTO, SimpleFollowUpOutcomeDTO } from "@/types/simple-follow-up";

export const followUpStatusSchema = z.enum(["BETTER", "SAME", "WORSE", "SOUGHT_CARE"]);
export const followUpCareSettingSchema = z.enum(["CLINIC", "EMERGENCY", "ADMITTED"]);

export const simpleFollowUpSchema = z.object({
  id: z.string(),
  session_id: z.string(),
  status: followUpStatusSchema,
  care_setting: followUpCareSettingSchema.nullable(),
  note: z.string().nullable(),
  flagged: z.boolean(),
  safety_label: z.string().nullable(),
  created_at: z.string(),
}) satisfies z.ZodType<SimpleFollowUpDTO>;

export const simpleFollowUpListSchema = z.object({
  session_id: z.string(),
  open: z.boolean(),
  closes_at: z.string().nullable(),
  window_days: z.number().int(),
  follow_ups: z.array(simpleFollowUpSchema),
}) satisfies z.ZodType<SimpleFollowUpListDTO>;

export const simpleFollowUpOutcomeSchema = z.object({
  follow_up: simpleFollowUpSchema,
  replayed: z.boolean(),
  next_step: z.enum(["EMERGENCY", "RETRIAGE", "CONTINUE_PLAN"]),
  safety_alert: z
    .object({ rule_id: z.string(), kind: z.enum(["EMERGENCY", "SELF_HARM"]), label: z.string() })
    .nullable(),
  safety_message: z.string().nullable(),
}) satisfies z.ZodType<SimpleFollowUpOutcomeDTO>;

/** Giới hạn ghi chú, khớp `MAX_FOLLOW_UP_NOTE_LENGTH` ở máy chủ. */
export const FOLLOW_UP_NOTE_MAX = 1000;

/** Biểu mẫu "Theo dõi sau kết quả" (React Hook Form + Zod). */
export const followUpFormSchema = z
  .object({
    status: followUpStatusSchema,
    care_setting: followUpCareSettingSchema.nullable(),
    note: z.string().max(FOLLOW_UP_NOTE_MAX, `Ghi chú tối đa ${FOLLOW_UP_NOTE_MAX} ký tự.`),
  })
  .refine((value) => value.status === "SOUGHT_CARE" || value.care_setting === null, {
    path: ["care_setting"],
    message: "Chỉ chọn nơi khám khi bạn đã đi khám.",
  });

export type FollowUpFormValues = z.infer<typeof followUpFormSchema>;
