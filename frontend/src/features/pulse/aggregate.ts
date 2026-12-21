import type { PulseQuestionKey } from "@/shared/api/types";

export interface PulseQuestionMeta {
  key: PulseQuestionKey;
  title: string;
  prompt: string;
}

export const PULSE_QUESTIONS: readonly PulseQuestionMeta[] = [
  {
    key: "satisfaction",
    title: "Overall satisfaction",
    prompt: "How satisfied are you with how the team is working this week?",
  },
  {
    key: "learning",
    title: "Learning & growth",
    prompt: "How much are you learning from your work and teammates this week?",
  },
  {
    key: "support",
    title: "Support & collaboration",
    prompt: "How well supported do you feel by your teammates this week?",
  },
] as const;

export interface PulseScaleOption {
  value: 1 | 2 | 3 | 4 | 5;
  label: string;
  shortLabel: string;
}

export const PULSE_SCALE_OPTIONS: readonly PulseScaleOption[] = [
  { value: 1, label: "1 — Very low", shortLabel: "Very low" },
  { value: 2, label: "2 — Low", shortLabel: "Low" },
  { value: 3, label: "3 — Neutral", shortLabel: "Neutral" },
  { value: 4, label: "4 — High", shortLabel: "High" },
  { value: 5, label: "5 — Very high", shortLabel: "Very high" },
] as const;

export function isValidIsoDate(value: unknown): value is string {
  if (typeof value !== "string") return false;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return false;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const parsed = new Date(Date.UTC(year, month - 1, day));
  return (
    parsed.getUTCFullYear() === year &&
    parsed.getUTCMonth() === month - 1 &&
    parsed.getUTCDate() === day
  );
}
