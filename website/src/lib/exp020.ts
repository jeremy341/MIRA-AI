export const EXP020_SPLIT = {
  train: 1000, dev: 200, benchmark: 805, confidence: 0.5, imageSize: 640,
  trainingSources: { TACO: 533, Roboflow: 287, TrashNet: 180 },
  developmentSources: { TACO: 70, Roboflow: 80, TrashNet: 50 },
  benchmarkSources: { TACO: 313, TrashNet: 492 },
} as const;

type Replay = { id: string; short: string; tp: number; fp: number; fn: number; selected: boolean };

// All rows used the same frozen 805-image panel and material-presence scoring.
export const EXP020_REPLAY = [
  { id: "EXP-014", short: "014", tp: 766, fp: 62, fn: 189, selected: false },
  { id: "EXP-022.00", short: "022.00", tp: 766, fp: 60, fn: 189, selected: false },
  { id: "EXP-020", short: "EXP-020", tp: 771, fp: 60, fn: 184, selected: true },
  { id: "EXP-020.02", short: ".02", tp: 767, fp: 64, fn: 188, selected: false },
  { id: "EXP-020.03", short: ".03", tp: 771, fp: 64, fn: 184, selected: false },
  { id: "EXP-020.04", short: ".04", tp: 750, fp: 71, fn: 205, selected: false },
  { id: "EXP-020.05", short: ".05", tp: 774, fp: 63, fn: 181, selected: false },
  { id: "EXP-020.06", short: ".06", tp: 773, fp: 64, fn: 182, selected: false },
  { id: "EXP-020.07", short: ".07", tp: 771, fp: 64, fn: 184, selected: false },
  { id: "EXP-020.08", short: ".08", tp: 763, fp: 64, fn: 192, selected: false },
] as const satisfies readonly Replay[];

export const microF1 = ({ tp, fp, fn }: Pick<Replay, "tp" | "fp" | "fn">) => (200 * tp) / (2 * tp + fp + fn);


const selectedReplay = EXP020_REPLAY.find((row) => row.selected)!;

/** Display facts for the selected checkpoint, derived from the same counts as the landscape. */
export const EXP020_RESULT = {
  experiment: selectedReplay.id,
  score: Number(microF1(selectedReplay).toFixed(2)),
  photos: EXP020_SPLIT.benchmark,
} as const;
