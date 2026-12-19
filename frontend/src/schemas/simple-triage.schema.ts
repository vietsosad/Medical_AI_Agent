import { z } from "zod";

import { simpleAgentSbarSchema, simpleReviewStatusSchema, simpleSatisfiedRequirementSchema } from "./simple-nurse.schema";

// Mức ESI luôn là số nguyên 1-5; 2.5 hay 0 là dữ liệu hỏng, không phải một mức.
const esiNumberSchema = z.number().int().min(1).max(5);

export const profileReviewSchema = z.object({
  code: z.literal("PROFILE_REVIEW_REQUIRED"),
  changed: z.boolean(),
  revision: z.string().regex(/^[a-f0-9]{64}$/),
  name: z.string(),
  relationship: z.string(),
  context: z.object({
    age: z.number().int().nullable(),
    gender: z.enum(["MALE", "FEMALE", "OTHER"]).nullable(),
    height_cm: z.number().nullable(),
    weight_kg: z.number().nullable(),
    bmi: z.number().nullable(),
    blood_type: z.string().nullable(),
    chronic_conditions: z.array(z.string()),
    allergies: z.array(z.string()),
    daily_medications: z.array(z.string()),
  }),
});

export type ProfileReview = z.infer<typeof profileReviewSchema>;

/**
 * Zod schemas validating `/api/v1/simple-triage/*` responses at the network
 * boundary -- same purpose as `triage-stream.schema.ts`, but for the much
 * smaller, un-nested `simple_agent` pilot contract (see
 * `@/types/simple-triage`). No SSE here: both pilot endpoints are plain JSON.
 */

/** Backend pre-LLM emergency screen hit -- see SimpleSafetyAlertDTO. */
export const simpleSafetyAlertSchema = z.object({
  rule_id: z.string(),
  kind: z.enum(["EMERGENCY", "SELF_HARM"]),
  label: z.string(),
  trigger: z.string(),
});

/**
 * The patient's view of a turn (src/simple_agent/patient_view.py). The engine's
 * reason note, tool calls, retrieval query, reason codes and corpus versions
 * stay in the stored audit snapshot and never reach this client (plan §7.1).
 * Unknown keys are stripped, so a backend that still sends them parses too.
 */
export const simpleTriageDecisionSchema = z.object({
  route: z.enum(["TRIAGE", "CLARIFY", "NON_CLINICAL", "GUARDRAIL"]),
  action: z.enum([
    "ASK_NEXT",
    "ASK_CONFIRMATION",
    "ASK_CLARIFICATION",
    "RESPOND",
    "REFUSE",
    "RETURN_MATCH",
    "RETURN_INCOMPLETE",
  ]),
  subject_type: z.enum(["SELF", "OTHER_PERSON"]),
  subject_label: z.string().nullable(),
  concepts: z.array(z.string()),
  accepted_fact_ids: z.array(z.string()),
  qualitative_observation_ids: z.array(z.string()),
  asserted_concept_ids: z.array(z.string()),
  negated_concept_ids: z.array(z.string()),
  question_target_id: z.string().nullable(),
  matched_esi_levels: z.array(esiNumberSchema),
  matched_atoms: z
    .array(z.object({
      atom_id: z.string(),
      decision_point: z.string().nullable(),
      criteria_text: z.string().nullable(),
      satisfied_requirements: z.array(simpleSatisfiedRequirementSchema).optional(),
    }))
    .optional(),
  // Gợi ý hiển thị cho người bệnh (src/simple_agent/answer_hints.py): chỉ để
  // vẽ nút trả lời nhanh và khung "Mình đã ghi nhận". `kind` và `value` cố ý
  // để lỏng -- một giá trị mới từ máy chủ không được làm hỏng cả lượt chat,
  // giao diện tự bỏ qua thứ nó không biết vẽ.
  question_input: z.object({ kind: z.string() }).nullable().optional(),
  recorded_facts: z
    .array(z.object({ fact_target_id: z.string(), name: z.string(), value: z.unknown() }))
    .optional(),
  recorded_symptoms: z.array(z.object({ concept_id: z.string(), label: z.string() })).optional(),
  safety_alert: simpleSafetyAlertSchema.optional(),
  degraded: z.boolean().optional(),
  // Versioned outcome of the turn (src/simple_agent/outcome.py); a new value
  // must not break a turn, so the strings stay open.
  status_v2: z.string().optional(),
  // ADR-0002 alert path: did the case reach the nurse queue, was this turn stored.
  handoff_confirmed: z.boolean().optional(),
  turn_recorded: z.boolean().optional(),
});

export const simpleTriageTurnResponseSchema = z.object({
  // Null only on an opening whose alert reply could not be stored (ADR-0002).
  session_id: z.string().nullable(),
  message: z.string(),
  decision: simpleTriageDecisionSchema,
});

export const simpleTriageSessionSummarySchema = z.object({
  session_id: z.string(),
  status: z.enum(["ACTIVE", "COMPLETED", "ABANDONED"]),
  profile_id: z.string().nullable(),
  initial_message: z.string(),
  turn_count: z.number(),
  started_at: z.string(),
  last_activity_at: z.string(),
  completed_at: z.string().nullable(),
  final_route: z.string().nullable(),
  final_action: z.string().nullable(),
  matched_esi_levels: z.array(esiNumberSchema),
  final_message: z.string().nullable(),
  final_concepts: z.array(z.string()),
  review_status: simpleReviewStatusSchema.nullable(),
  is_overridden: z.boolean(),
  final_esi: esiNumberSchema.nullable(),
  decision_type: z.enum(["CONFIRM_ESI", "ADJUST_ESI"]).nullable().default(null),
  decision_reason_code: z.string().nullable().default(null),
  decision_note: z.string().nullable().default(null),
  reviewer_name: z.string().nullable().default(null),
  reviewed_at: z.string().nullable().default(null),
  review_display_status: z.enum(["APPROVED", "OVERRIDDEN", "PENDING_REVIEW"]),
  unread_from_staff: z.number(),
  attention_required: z.boolean().default(false),
  attention_reason: z.string().nullable().default(null),
  attention_raised_at: z.string().nullable().default(null),
  attention_acknowledged_at: z.string().nullable().default(null),
  escalation_due: z.boolean().default(false),
  corpus_release_id: z.string().nullable().default(null),
  // "Theo dõi sau kết quả" (src/simple_agent/follow_ups.py). Mặc định an toàn
  // cho máy chủ cũ chưa có các trường này: cửa sổ đóng, chưa có lượt nào.
  follow_up_open: z.boolean().default(false),
  follow_up_closes_at: z.string().nullable().default(null),
  follow_up_count: z.number().int().default(0),
  last_follow_up_at: z.string().nullable().default(null),
  last_follow_up_status: z.enum(["BETTER", "SAME", "WORSE", "SOUGHT_CARE"]).nullable().default(null),
});

export const simpleTriageMessageRowSchema = z.object({
  turn_index: z.number(),
  sender: z.enum(["PATIENT", "AGENT"]),
  content: z.string(),
  route: z.string().nullable(),
  action: z.string().nullable(),
  question_target_id: z.string().nullable(),
  // `.partial()`: `{}` on PATIENT rows, a (possibly not-yet-extended-with-
  // every-future-field) decision dict on AGENT rows -- see
  // giữ nguyên theo hợp đồng backend. Dữ liệu chẩn đoán nội bộ, không phải
  // contract this app's behavior depends on.
  decision_snapshot: simpleTriageDecisionSchema.partial(),
  created_at: z.string(),
});

export const simpleTriageSessionDetailSchema = simpleTriageSessionSummarySchema.extend({
  profile_review_action: z.enum(["CONFIRM", "SKIP"]).nullish(),
  messages: z.array(simpleTriageMessageRowSchema),
  sbar: simpleAgentSbarSchema.nullable(),
});
