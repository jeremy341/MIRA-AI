<script lang="ts">
  import type { Dictionary } from '$i18n';
  import type { Locale } from '$i18n/config';
  import { HIGHLIGHT_IDS, landscapeRows } from '$lib/landscape-data';
  import ExperimentLandscape from './ExperimentLandscape.svelte';
  import Wave from '../Wave.svelte';
  import HomeSection from './HomeSection.svelte';

  /**
   * Original experiment sequence, scored only on the frozen 805-photo benchmark. The chart falls back to flat bars when
   * WebGL is missing, the screen is narrow or the viewer prefers reduced motion, and the same numbers are always
   * available without WebGL.
   */
  let { lang, dict }: { lang: Locale; dict: Dictionary } = $props();

  const l = $derived(dict.home.landscape);
  const rows = $derived(landscapeRows(lang, l));
  const labels = $derived({
    chartLabel: l.chartLabel,
    stageA: l.stageA,
    stageB: l.stageB,
    metricA: l.metricA,
    metricB: l.metricB,
    noScore: l.noScore,
    noScoreShort: l.noScoreShort,
    axisTick: l.axisTick,
    highlighted: l.highlighted,
    hint: l.hint,
    hintFlat: l.hintFlat,
    resetView: l.resetView
  });
</script>

<!-- Waves lead into and out of the blue band. -->
<div class="bg-app">
  <Wave fill="var(--brand)" />
</div>

<HomeSection id="landscape" title={l.title} lede={l.lede} tone="brand" class="!pt-10">
  <p class="mx-auto mb-6 max-w-[68ch] rounded-xl border border-white/25 bg-brand-deep px-5 py-3.5 text-center text-[0.9375rem] leading-[1.55]">
    {l.note}
  </p>

  <figure class="card on-light !rounded-3xl p-4 sm:p-8">
    <ul aria-label={l.legendLabel} class="mb-4 flex flex-wrap gap-x-5 gap-y-2 text-[0.8125rem] text-ink-soft">
      <li class="flex items-center gap-2">
        <span class="size-3 rounded-sm bg-accent" aria-hidden="true"></span>{HIGHLIGHT_IDS.join(', ')}: {l.highlighted}
      </li>
      <li class="flex items-center gap-2">
        <span class="size-3 rounded-sm bg-(--mira-stage-a)" aria-hidden="true"></span>{l.stageA} ({l.metricA})
      </li>
      <li class="flex items-center gap-2">
        <span class="size-3 rounded-sm bg-(--mira-stage-b)" aria-hidden="true"></span>{l.stageB} ({l.metricB})
      </li>
      <li class="flex items-center gap-2">
        <span class="h-2 w-3 rounded-sm border border-rule-strong" aria-hidden="true"></span>{l.noScore}
      </li>
    </ul>

    {#key lang}
      <ExperimentLandscape {rows} {lang} {labels} />
    {/key}

    <figcaption class="mt-4 text-[0.875rem] leading-snug text-ink-soft">
      {l.caption}
      <a class="ml-1 underline" href="https://github.com/jeremy341/MIRA-AI/blob/41152dba95673ad6c4e898052349718c333f8390/results/phase_b_current_models.md">{l.benchmarkSource}</a>
    </figcaption>
  </figure>
</HomeSection>

<div class="on-brand">
  <Wave fill="var(--app)" />
</div>
