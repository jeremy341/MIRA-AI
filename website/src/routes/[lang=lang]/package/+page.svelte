<script lang="ts">
  import { getDictionary } from '$i18n';
  import { getPackageCopy } from '$i18n/package';
  import Canvas from '$lib/components/Canvas.svelte';
  import Seo from '$lib/components/Seo.svelte';
  import Commands from '$lib/components/package/Commands.svelte';
  import Install from '$lib/components/package/Install.svelte';
  import Judged from '$lib/components/package/Judged.svelte';
  import Links from '$lib/components/package/Links.svelte';
  import Models from '$lib/components/package/Models.svelte';
  import PackageHeader from '$lib/components/package/PackageHeader.svelte';
  import Quickstart from '$lib/components/package/Quickstart.svelte';
  import Requirements from '$lib/components/package/Requirements.svelte';
  import Status from '$lib/components/package/Status.svelte';

  /**
   * The developer's route: a README with good typography. What the package is, a four step quickstart, install,
   * how a detection is judged, the command reference, the models, requirements, an honest status and the
   * download figure. Words are in src/i18n/package; commands, flags, files and scores are in
   * lib/components/package/package-data.ts.
   *
   * One reading column under the hero, with a single row of section links instead of a side pane. The links
   * wrap on wide screens and scroll sideways on phones, so nothing is hidden behind a menu.
   */
  let { data } = $props();

  const lang = $derived(data.lang);
  const dict = $derived(getDictionary(lang));
  const t = $derived(getPackageCopy(lang));
  const meta = $derived(dict.meta.pages.package);

  const SECTION_IDS = ['quickstart', 'install', 'judged', 'commands', 'models', 'requirements', 'status', 'links'] as const;
  const sections = $derived(SECTION_IDS.map((id) => ({ id, label: t.contents[id] })));
</script>

<Seo {lang} path="/package" title={meta.title} description={meta.description} />

<PackageHeader {lang} {dict} {t} />

<nav aria-label={meta.title} class="sticky top-0 z-30 border-b border-rule bg-app/95 backdrop-blur-sm">
  <Canvas class="py-2.5">
    <ul class="flex gap-2 overflow-x-auto whitespace-nowrap [scrollbar-width:none] sm:flex-wrap">
      {#each sections as section, i (section.id)}
        <li>
          <a
            href="#{section.id}"
            class="inline-flex min-h-9 items-center gap-2 rounded-full border border-rule bg-surface px-3.5 text-[0.8125rem] text-ink-soft transition-colors hover:border-rule-strong hover:text-ink"
          >
            <span class="font-mono text-[0.6875rem] text-ink-faint">{i + 1}</span>
            {section.label}
          </a>
        </li>
      {/each}
    </ul>
  </Canvas>
</nav>

<div class="package-page mx-auto w-full max-w-[60rem]">
  <Quickstart {lang} {dict} {t} />
  <Install {dict} {t} />
  <Judged {lang} {dict} {t} />
  <Commands {lang} {t} />
  <Models {lang} {dict} {t} />
  <Requirements {lang} {t} />
  <Status {lang} {t} />
  <Links {lang} {dict} {t} />
</div>

<style>
  /* Anchors land below the sticky link row, not under it. */
  .package-page :global(section[id]) {
    scroll-margin-top: 4.5rem;
  }
</style>
