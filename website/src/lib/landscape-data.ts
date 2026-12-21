import type { Dictionary } from "$i18n";
import type { Locale } from "$i18n/config";
import { formatScoreLocale } from "$i18n/format";
import { EXPERIMENTS } from "./experiments";
import { EXP020_REPLAY, microF1 } from "./exp020";
import legacyReplay from "./legacy-replay.json";

export type LandscapeCopy = Dictionary["home"]["landscape"];
export const HIGHLIGHT_IDS = ["EXP-020"] as const;

export type LandscapeRow = {
  id: string;
  short: string;
  stage: "A" | "B";
  value: number | null;
  metric: string;
  valueText: string;
  model: string;
  split: string;
  highlight: boolean;
};

// PyTorch-only counts from the archived Phase B report. Same 805-photo membership,
// 640 px, 0.50 confidence. A missing comparable checkpoint is null, not zero.
// https://github.com/jeremy341/MIRA-AI/blob/41152dba95673ad6c4e898052349718c333f8390/results/phase_b_current_models.json
type LegacyRun = { mode: string; input?: number[]; requested_imgsz?: number; all: { tp: number; fp: number; fn: number } };
const LEGACY_REPLAY: Partial<Record<string, LegacyRun>> = legacyReplay;

const ARCHIVED_COUNTS: Partial<Record<string, readonly [tp: number, fp: number, fn: number]>> = {
  "EXP-006": [696, 139, 259],
  "EXP-011": [710, 110, 245],
  "EXP-013": [668, 95, 287],
  "EXP-014": [766, 62, 189],
  "EXP-015": [651, 79, 304],
  "EXP-016": [86, 95, 869],
  "EXP-017": [742, 61, 213],
  "EXP-018": [472, 16, 483],
  "EXP-019": [472, 16, 483],
};

export function landscapeRows(lang: Locale, t: LandscapeCopy): LandscapeRow[] {
  const models: Record<string, string> = t.models;
  const makeRow = (id: string, stage: "A" | "B", model: string, value: number | null, settings = "640 px · PyTorch"): LandscapeRow => ({
    id,
    short: id === "EXP-020" ? id : id.slice(4),
    stage,
    value,
    metric: value === null ? t.noScore : t.metricB,
    valueText: value === null ? t.noScore : formatScoreLocale(lang, Number(value.toFixed(2)), true),
    model,
    split: value === null ? t.noScore : `${t.benchmarkSplit} · ${settings}`,
    highlight: id === "EXP-020",
  });
  const historical = EXPERIMENTS.map(({ id, stage, model }) => {
    const legacy = LEGACY_REPLAY[id];
    if (legacy) {
      const settings = legacy.mode === "detector-int8"
        ? `${legacy.requested_imgsz} px · INT8 (TFLite)`
        : `${legacy.input?.[0]} px · ${legacy.mode === "classifier-int8" ? "INT8 (TFLite)" : "Keras"} · ${t.classifierRule}`;
      return makeRow(id, stage, models[id] ?? model, microF1(legacy.all), settings);
    }
    const counts = ARCHIVED_COUNTS[id];
    const value = counts ? microF1({ tp: counts[0], fp: counts[1], fn: counts[2] }) : null;
    return makeRow(id, stage, models[id] ?? model, value);
  });
  const selected = EXP020_REPLAY.find((row) => row.selected)!;
  return [...historical, makeRow("EXP-020", "B", "YOLO11n · EXP-020.01", microF1(selected))];
}
