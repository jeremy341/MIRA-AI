import type { ClassName } from '../types';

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
