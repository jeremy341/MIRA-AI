import { describe, expect, it } from "vitest";
import { getDictionary } from "../i18n";
import { getPackageCopy } from "../i18n/package";
import { structuredDataScript } from "./structured-data";
import { EXP020_RESULT as siteReplayFact } from "./exp020";
import { SITE_URL, PYPI_LATEST_VERSION } from "./site";

describe("EXP-020 website release facts", () => {
  it("uses the selected 805-photo material-presence result as the headline observation", () => {
    expect(siteReplayFact.score).toBe(86.34);
    expect(siteReplayFact.photos).toBe(805);
    const graph = JSON.parse(structuredDataScript({
      lang: "en", path: "/", canonicalUrl: `${SITE_URL}/en/`, title: "MIRA", description: "",
    }))["@graph"];
    const observation = graph.find((entry: { "@type": string }) => entry["@type"] === "Observation");
    expect(observation.name).toMatch(/EXP-020/);
    expect(observation.measuredProperty.name).toMatch(/micro-F1/i);
    expect(observation.measurementTechnique).toContain("805");
    expect(observation.measuredValue.value).toBe(siteReplayFact.score);
  });

  it.each(["en", "de"] as const)("introduces the same selected model without claiming that the current stable wheel includes it (%s)", (lang) => {
    expect(getDictionary(lang).home.hero.benchmark).toContain("EXP-020");
    expect(PYPI_LATEST_VERSION).toBe("1.1.0");
    const models = getPackageCopy(lang).models;
    expect(models.researchNote).toContain("EXP-020.01");
    expect(models.releaseCandidateNote).toContain("2.0.0rc2");
    expect(models.releaseCandidateNote).toContain("1.1.0");
  });
});
