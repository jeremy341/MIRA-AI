import { describe, it, expect } from 'vitest';
import { defaultPolicy, validatePolicy, mergeFeed, replaySummary } from './sorting-logic';

describe('sorting logic', () => {
  it('reports server policy limits', () => {
    expect(validatePolicy({ ...defaultPolicy(), min_frames: 0, reject_bin: '' })).toEqual(['reject_bin must not be empty', 'min_frames must be 1 or more']);
  });
  it('keeps the newest 50 decisions and freezes while paused', () => {
    const items = Array.from({ length: 55 }, (_, track_id) => ({ track_id, frame_index: track_id, class_name: 'glass' as const, bin: 'bin_1', confidence: 0.8, agreement: 1, frames_seen: 3, rejected: false, reason: '', ts: new Date(track_id * 1000).toISOString() }));
    expect(mergeFeed([], items, false)).toHaveLength(50);
    expect(mergeFeed(items.slice(0, 2), items.slice(2), true)).toEqual(items.slice(0, 2));
  });
  it('summarizes rejected decisions by reason and bin', () => {
    const d = { track_id: 1, frame_index: 1, class_name: 'glass' as const, bin: 'reject', confidence: 0.2, agreement: 1, frames_seen: 3, rejected: true, reason: 'low confidence' };
    expect(replaySummary([d])).toEqual({ bins: { reject: 1 }, reasons: { 'low confidence': 1 } });
  });
});
