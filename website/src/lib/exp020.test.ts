import { describe, expect, it } from "vitest";
import { EXP020_REPLAY, EXP020_SPLIT, microF1 } from "./exp020";

describe("EXP-020 benchmark", () => {
  it("keeps the training, development and replay counts separate", () => {
    expect([EXP020_SPLIT.train, EXP020_SPLIT.dev, EXP020_SPLIT.benchmark]).toEqual([1000, 200, 805]);
    expect(Object.values(EXP020_SPLIT.trainingSources).reduce<number>((a, b) => a + b, 0)).toBe(1000);
    expect(Object.values(EXP020_SPLIT.benchmarkSources).reduce<number>((a, b) => a + b, 0)).toBe(805);
    expect(EXP020_REPLAY.every((row) => row.tp + row.fn === 955)).toBe(true);
  });

  it("does not claim the selected checkpoint has the highest numeric score", () => {
    const selected = EXP020_REPLAY.find((row) => row.selected)!;
    const best = EXP020_REPLAY.toSorted((a, b) => microF1(b) - microF1(a))[0];
    expect(best.id).toBe("EXP-020.05");
    expect(best.fp - selected.fp).toBe(3);
  });
});
