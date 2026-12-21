import { describe, expect, it } from "vitest";
import { getDictionary } from "$i18n";
import { EXPERIMENTS } from "./experiments";
import { HIGHLIGHT_IDS, landscapeRows } from "./landscape-data";
import { TILE_HEIGHT, UNITS_PER_PERCENT, layoutRows } from "./landscape/layout";

describe("landscape data", () => {
  const rows = landscapeRows("en", getDictionary("en").home.landscape);

  it("preserves the original 19 experiments and adds only EXP-020", () => {
    expect(rows.map((row) => row.id)).toEqual([...EXPERIMENTS.map((row) => row.id), "EXP-020"]);
    expect(rows.map((row) => row.id).filter((id) => id.startsWith("EXP-020"))).toEqual(["EXP-020"]);
  });

  it("includes the recovered classifiers and exported detectors on the same 805 photos", () => {
    const row = (id: string) => rows.find((row) => row.id === id)!;
    for (const id of ["001", "002", "003", "004", "007", "009", "010", "012"]) {
      expect(row("EXP-" + id).value).not.toBeNull();
      expect(row("EXP-" + id).metric).toBe("Micro-F1");
      expect(row("EXP-" + id).split).toContain("805");
    }
    expect(row("EXP-001").split).toContain("1 label");
    expect(row("EXP-009").split).toContain("INT8");
    expect(row("EXP-005").value).toBeNull();
    expect(row("EXP-008").value).toBeNull();
  });

  it("uses the frozen replay scores instead of old validation values", () => {
    const score = (id: string) => rows.find((row) => row.id === id)?.valueText;
    expect(score("EXP-014")).toBe("85.92%");
    expect(score("EXP-018")).toBe("65.42%");
    expect(score("EXP-019")).toBe("65.42%");
    expect(score("EXP-020")).toBe("86.34%");
    expect(rows.find((row) => row.id === "EXP-020")?.short).toBe("EXP-020");
    expect(rows.filter((row) => row.highlight).map((row) => row.id)).toEqual([...HIGHLIGHT_IDS]);
  });
});

describe("landscape layout", () => {
  const layout = layoutRows(landscapeRows("en", getDictionary("en").home.landscape));

  it("makes column height equal to the recorded score", () => {
    for (const column of layout.columns) {
      if (column.value === null) expect(column.height).toBe(TILE_HEIGHT);
      else expect(column.height).toBeCloseTo(column.value * UNITS_PER_PERCENT, 10);
    }
  });

  it("keeps Stage A left of Stage B with a gap, and no two columns overlap", () => {
    const xs = layout.columns.map((column) => column.x);
    expect(xs).toEqual(xs.toSorted((a, b) => a - b));
    const lastA = layout.columns.filter((column) => column.stage === "A").at(-1)!;
    const firstB = layout.columns.find((column) => column.stage === "B")!;
    expect(firstB.x - lastA.x).toBeGreaterThan(1.2);
    for (let i = 1; i < xs.length; i++) expect(xs[i] - xs[i - 1]).toBeGreaterThanOrEqual(0.9);
  });

  it("anchors a label under every column and a value above highlighted columns and tiles", () => {
    for (const column of layout.columns) expect(layout.anchors.some((anchor) => anchor.key === `id:${column.id}`)).toBe(true);
    const valueKeys = layout.anchors.filter((anchor) => anchor.kind === "value").map((anchor) => anchor.key);
    expect(valueKeys).toEqual(
      expect.arrayContaining(["value:EXP-014", "value:EXP-018", "value:EXP-019", "value:EXP-007", "value:EXP-010", "value:EXP-012"]),
    );
  });
});
