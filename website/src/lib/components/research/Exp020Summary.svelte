<script lang="ts">
  import { localePath, type Locale } from '$i18n/config';
  import { formatInt } from '$i18n/format';
  import type { ResearchDictionary } from '$i18n/research';
  import { EXP020_SPLIT } from '$lib/exp020';
  import { fill } from './context';

  let { lang, copy, vars }: {
    lang: Locale;
    copy: ResearchDictionary['exp020'];
    vars: Record<string, string>;
  } = $props();

  const sources = (counts: Record<string, number>) =>
    Object.entries(counts).map(([name, count]) => `${formatInt(lang, count)} ${name}`).join(' · ');
  const sets = $derived([
    { label: copy.counts.train, count: vars.exp020Train, sources: EXP020_SPLIT.trainingSources },
    { label: copy.counts.dev, count: vars.exp020Dev, sources: EXP020_SPLIT.developmentSources },
    { label: copy.counts.benchmark, count: vars.exp020Replay, sources: EXP020_SPLIT.benchmarkSources }
  ]);
</script>

<section id="exp020" aria-labelledby="exp020-title" class="card mt-8 min-w-0 scroll-mt-24 p-5 sm:p-8">
  <h2 id="exp020-title" class="text-xl font-semibold text-ink">{copy.title}</h2>
  <p class="mt-1.5 text-[0.9375rem] text-ink-soft">{copy.subtitle}</p>
  <dl class="mt-5 grid gap-2 sm:grid-cols-3">
    {#each sets as set (set.label)}
      <div class="min-w-0 rounded-xl bg-tint px-3 py-3.5">
        <dt class="text-[0.875rem] font-semibold text-ink-soft">{set.label}</dt>
        <dd class="mt-0.5 font-mono text-lg font-semibold tabular text-brand-ink">{set.count}</dd>
        <dd class="mt-1 text-[0.8125rem] leading-snug text-muted-foreground">{sources(set.sources)}</dd>
      </div>
    {/each}
  </dl>
  <p class="mt-4 max-w-[70ch] text-[0.9375rem] leading-relaxed text-ink-soft">{fill(vars, copy.method)}</p>
  <p class="mt-1.5 max-w-[70ch] text-[0.9375rem] leading-relaxed text-ink-soft">{fill(vars, copy.selection)}</p>
  <a class="mt-3 inline-block text-[0.875rem] font-semibold text-brand-ink underline underline-offset-2" href={localePath(lang, '/#landscape')}>
    {copy.compare}
  </a>
</section>
