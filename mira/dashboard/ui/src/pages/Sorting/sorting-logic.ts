import { CLASS_NAMES, type ClassName } from '../../lib/types';

export interface SortPolicy {
  bins: Record<ClassName, string>; reject_bin: string; trigger: 'immediate' | 'line' | 'zone';
  line_axis: 'x' | 'y'; line_position: number; line_direction: 'any' | 'positive' | 'negative';
  zone: [number, number, number, number]; min_frames: number; min_confidence: number;
  min_agreement: number; min_area_fraction: number; min_gap_frames: number; max_queue: number; max_age: number;
}
export interface SortDecision {
  track_id: number; frame_index: number; class_name: ClassName | null; bin: string; confidence: number;
  agreement: number; frames_seen: number; rejected: boolean; reason: string; ts?: string;
}
export interface SortStats {
  frames: number; decisions: number; per_bin: Record<string, number>; per_class: Record<string, number>;
  rejected_reasons: Record<string, number>; commands_sent: number; commands_failed: number; dropped?: number; merged?: number; undecided_tracks: number;
}
export interface SortStatus { running: boolean; driver: string; started_at: string | null; policy: SortPolicy; stats: SortStats; recent_decisions: SortDecision[]; bins: Record<string, number> }
export interface SortReplay { session_id: string; frames: number; decisions: SortDecision[]; stats: SortStats; policy: SortPolicy }
export function defaultPolicy(): SortPolicy {
  return { bins: Object.fromEntries(CLASS_NAMES.map((name, index) => [name, `bin_${index + 1}`])) as Record<ClassName, string>, reject_bin: 'reject', trigger: 'immediate', line_axis: 'y', line_position: 0.5, line_direction: 'any', zone: [0.25, 0.25, 0.75, 0.75], min_frames: 3, min_confidence: 0.5, min_agreement: 0.6, min_area_fraction: 0.002, min_gap_frames: 0, max_queue: 5, max_age: 5 };
}
export function validatePolicy(p: SortPolicy): string[] {
  const errors: string[] = [];
  for (const name of Object.keys(p.bins)) if (!(CLASS_NAMES as readonly string[]).includes(name)) errors.push(`bins: unknown class '${name}' (classes are ${CLASS_NAMES.join(', ')})`);
  if (!p.reject_bin) errors.push('reject_bin must not be empty');
  for (const key of ['min_confidence', 'min_agreement', 'min_area_fraction', 'line_position'] as const) if (!Number.isFinite(p[key]) || p[key] < 0 || p[key] > 1) errors.push(`${key} must be between 0 and 1`);
  if (!Number.isInteger(p.min_frames) || p.min_frames < 1) errors.push('min_frames must be 1 or more');
  for (const key of ['min_gap_frames', 'max_queue', 'max_age'] as const) if (!Number.isInteger(p[key]) || p[key] < 0) errors.push(`${key} must be 0 or more`);
  if (!['immediate', 'line', 'zone'].includes(p.trigger)) errors.push('trigger must be one of immediate, line, zone');
  if (!['x', 'y'].includes(p.line_axis)) errors.push('line_axis must be x or y');
  if (!['any', 'positive', 'negative'].includes(p.line_direction)) errors.push('line_direction must be one of any, positive, negative');
  const [x1,y1,x2,y2] = p.zone;
  if (!(0 <= x1 && x1 < x2 && x2 <= 1 && 0 <= y1 && y1 < y2 && y2 <= 1)) errors.push('zone must be x1, y1, x2, y2 as fractions with x1 < x2 and y1 < y2');
  return errors;
}
export function mergeFeed(current: SortDecision[], incoming: SortDecision[], paused: boolean): SortDecision[] {
  if (paused) return current;
  const unique = new Map<string, SortDecision>();
  for (const item of [...incoming, ...current]) unique.set(`${item.ts}:${item.track_id}:${item.frame_index}`, item);
  return [...unique.values()].sort((a,b) => (b.ts ?? '').localeCompare(a.ts ?? '')).slice(0, 50);
}
export function replaySummary(decisions: SortDecision[]) {
  const bins: Record<string, number> = {}, reasons: Record<string, number> = {};
  for (const d of decisions) { bins[d.bin] = (bins[d.bin] ?? 0) + 1; if (d.rejected) reasons[d.reason] = (reasons[d.reason] ?? 0) + 1; }
  return { bins, reasons };
}
