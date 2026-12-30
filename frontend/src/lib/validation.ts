import { z } from "zod";
import type { TicketInput } from "../types/contract";

export const ticketSchema = z.object({
  request_type: z.enum(["repair", "complaint", "billing", "other"], {
    errorMap: () => ({ message: "Chọn loại yêu cầu hợp lệ" }),
  }),
  location: z.string().trim().min(1, "Bắt buộc nhập vị trí"),
  phone: z
    .string()
    .trim()
    .nullable()
    .optional()
    .transform((v) => (v === null || v === undefined || v === "" ? null : v)),
  user_priority: z.enum(["low", "medium", "high", "urgent"], {
    errorMap: () => ({ message: "Chọn mức ưu tiên hợp lệ" }),
  }),
  preferred_time: z
    .string()
    .trim()
    .nullable()
    .transform((v) => (v === "" ? null : v)),
  content: z.string().trim().min(3, "Nội dung quá ngắn (≥ 3 ký tự)"),
});

export type FieldErrors = Partial<Record<keyof TicketInput | "_json", string>>;

export function validateTicket(input: unknown): {
  data?: TicketInput;
  errors: FieldErrors;
} {
  const result = ticketSchema.safeParse(input);
  if (result.success) {
    return { data: result.data, errors: {} };
  }
  const errors: FieldErrors = {};
  for (const issue of result.error.issues) {
    const field = issue.path[0] as keyof TicketInput | undefined;
    if (field && !errors[field]) {
      errors[field] = issue.message;
    }
  }
  return { errors };
}
