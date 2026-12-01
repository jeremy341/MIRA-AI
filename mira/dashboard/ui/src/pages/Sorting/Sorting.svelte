<script lang="ts">
  import { onMount } from 'svelte';
  import { api, describeError } from '../../lib/api';
  import { ApiError } from '../../lib/api/errors';
  import Button from '../../lib/components/Button.svelte';
  import Card from '../../lib/components/Card.svelte';
  import ClassChip from '../../lib/components/ClassChip.svelte';
  import Notice from '../../lib/components/Notice.svelte';
  import PageHeader from '../../lib/components/PageHeader.svelte';
  import { eventsFeed } from '../../lib/realtime/events-feed';
  import { startPolling } from '../../lib/poll';
  import { CLASS_NAMES, type SessionSummary } from '../../lib/types';
  import { mergeFeed, validatePolicy, type SortDecision, type SortPolicy, type SortReplay, type SortStatus } from './sorting-logic';

  let status = $state<SortStatus | null>(null), policy = $state<SortPolicy | null>(null), saved = $state('');
  let sessions = $state<SessionSummary[]>([]), selected = $state(''), useForm = $state(false), replay = $state<SortReplay | null>(null);
  let feed = $state<SortDecision[]>([]), hovered = $state(false), focused = $state(false), filter = $state(''), rejectedOnly = $state(false);
  let liveError = $state(''), policyError = $state(''), replayError = $state(''), sessionsError = $state('');
  let busy = $state(false), saving = $state(false), replaying = $state(false), sessionLoading = $state(true);
  const paused = $derived(hovered || focused);
  const dirty = $derived(policy !== null && JSON.stringify(policy) !== saved);
  const problems = $derived(policy ? validatePolicy(policy) : []);
  const visible = $derived((replay?.decisions ?? []).filter(d => (!rejectedOnly || d.rejected) && `${d.track_id} ${d.class_name ?? ''} ${d.bin} ${d.reason}`.toLowerCase().includes(filter.toLowerCase())));
  async function refresh() {
    try { const next = await api.v1.getSortingStatus(); status = next; feed = mergeFeed(feed, next.recent_decisions, paused); liveError = ''; }
    catch (e) { liveError = describeError(e, 'Sorting status could not be loaded.'); }
  }
  async function loadPolicy() { try { policy = await api.v1.getSortingPolicy(); saved = JSON.stringify(policy); policyError = ''; } catch(e) { policyError = describeError(e); } }
  async function loadSessions() { sessionLoading = true; try { sessions = (await api.v1.listSessions({ limit: 500 })).sessions.filter(s => s.status !== 'active'); selected = sessions[0]?.id ?? ''; sessionsError = ''; } catch(e) { sessionsError = describeError(e); } finally { sessionLoading = false; } }
  onMount(() => {
    void loadPolicy(); void loadSessions();
    const stop = startPolling(refresh, { intervalMs: 5000 });
    const unsub = eventsFeed.subscribe(event => {
      if (event.type === 'sorting_decision') feed = mergeFeed(feed, [event.data as unknown as SortDecision], paused);
      if (event.type === 'sorting_state' || event.type === 'sorting_command') void refresh();
    }, ['sorting_decision', 'sorting_command', 'sorting_state']);
    return () => { stop(); unsub(); };
  });
  async function toggle() { busy = true; liveError = ''; try { status = status?.running ? await api.v1.stopSorting() : await api.v1.startSorting(); await refresh(); } catch(e) { liveError = describeError(e); } finally { busy = false; } }
  async function reset() { try { policy = await api.v1.getSortingDefault(); policyError = ''; } catch(e) { policyError = describeError(e); } }
  async function save() { if (!policy || problems.length) return; saving = true; try { policy = await api.v1.saveSortingPolicy($state.snapshot(policy)); saved = JSON.stringify(policy); policyError = ''; } catch(e) { policyError = describeError(e); } finally { saving = false; } }
  async function runReplay() { if (!selected || (useForm && (!policy || problems.length))) return; replaying = true; replayError = ''; replay = null; try { replay = await api.v1.replaySorting(selected, useForm && policy ? $state.snapshot(policy) : undefined); } catch(e) { replayError = e instanceof ApiError && e.status === 422 && typeof e.detail === 'string' && e.detail.toLowerCase().includes('frame size') ? 'This session was recorded before frame sizes were saved, so line and zone triggers cannot be replayed.' : describeError(e); } finally { replaying = false; } }
  function unhover() { hovered = false; if (!focused) void refresh(); }
  function unfocus() { focused = false; if (!hovered) void refresh(); }
  const percent = (value: number) => `${Math.round(value * 100)}%`;
  const numbers = [
    { key: 'min_frames', label: 'Minimum frames', help: 'An object must be seen in this many frames. This filters one-frame flicker.', min: 1, step: 1 },
    { key: 'min_area_fraction', label: 'Minimum area fraction', help: 'Boxes smaller than this fraction of the image are ignored.', min: 0, max: 1, step: 0.001 },
    { key: 'min_gap_frames', label: 'Minimum gap frames', help: 'Frames to wait between commands. Decisions in between queue up.', min: 0, step: 1 },
    { key: 'max_queue', label: 'Maximum queue', help: 'More waiting decisions than this are dropped and counted.', min: 0, step: 1 },
    { key: 'max_age', label: 'Maximum age', help: 'An object not seen for this many frames is forgotten.', min: 0, step: 1 },
  ] as const;
</script>

<PageHeader title="Sorting" description="Control live sorting, adjust the policy, and replay recorded sessions." />
<div class="layout">
  <div class="column">
    <Card title="Live sorting" description="Decisions from the current stream.">
      {#if liveError}<Notice tone="danger"><p>{liveError}</p></Notice>{/if}
      {#if !status && !liveError}<p role="status">Loading sorting status...</p>{:else if status}
        <div class="live-head"><div><strong>{status.running ? 'Running' : 'Stopped'}</strong><p class="help">Driver: {status.driver} · Started: {status.started_at ? new Date(status.started_at).toLocaleString() : 'Not started'}</p></div><Button busy={busy} onclick={toggle}>{status.running ? 'Stop' : 'Start'}</Button></div>
        {#if status.driver === 'simulated'}<Notice tone="warning"><p>Simulated: nothing is moved</p></Notice>{/if}
        <h3>Bins</h3>
        {#if Object.keys(status.bins).length === 0}<p class="help">No decisions yet.</p>{:else}
          <ul class="bars">{#each Object.entries(status.bins) as [bin, count]}<li><div class="bar-label"><span>{bin}{bin === status.policy.reject_bin ? ' (reject)' : ''}</span><strong>{count}</strong></div><div class="track"><div class:reject={bin === status.policy.reject_bin} class="bar" style:width={`${Math.max(2, count / Math.max(...Object.values(status.bins)) * 100)}%`}></div></div></li>{/each}</ul>
        {/if}
        <h3>Live decisions</h3><p class="help">Newest first. Hover or focus the feed to pause updates.</p>
        <!-- svelte-ignore a11y_no_noninteractive_tabindex: keyboard users need to pause and scroll this feed -->
        <div class="feed" tabindex="0" role="region" aria-label="Live decisions" onmouseenter={() => hovered = true} onmouseleave={unhover} onfocusin={() => focused = true} onfocusout={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) unfocus(); }}>
          {#if feed.length === 0}<p class="help">No decisions yet.</p>{:else}<ol>{#each feed as d}<li><span class="mono">{d.ts ? new Date(d.ts).toLocaleTimeString() : '—'} · #{d.track_id}</span> {#if d.class_name}<ClassChip className={d.class_name} />{:else}Unknown{/if} <span>→ {d.bin} · {percent(d.confidence)}</span>{#if d.rejected}<span class="rejected">Rejected: {d.reason}</span>{/if}</li>{/each}</ol>{/if}
        </div>
      {/if}
    </Card>
    <Card title="Replay" description="Try a policy against a recorded session.">
      {#if sessionsError}<Notice tone="danger"><p>{sessionsError}</p></Notice><Button variant="secondary" onclick={loadSessions}>Retry</Button>{:else if sessionLoading}<p role="status">Loading sessions...</p>{:else if sessions.length === 0}<p>No recorded sessions yet.</p>{:else}
        <label>Recorded session<select bind:value={selected}>{#each sessions as session}<option value={session.id}>{session.name}</option>{/each}</select></label>
        <label class="check"><input type="checkbox" bind:checked={useForm} /> Use the policy currently in the form, including unsaved changes</label>
        <Button busy={replaying} disabled={useForm && (!policy || problems.length > 0)} onclick={runReplay}>Run replay</Button>
      {/if}
      {#if replayError}<Notice tone={replayError.startsWith('This session was recorded') ? 'info' : 'danger'}><p>{replayError}</p></Notice>{/if}
      {#if replay}
        <p class="summary">{replay.frames} frames · {replay.decisions.length} decisions{#if replay.stats.dropped !== undefined} · {replay.stats.dropped} dropped{/if}{#if replay.stats.merged !== undefined} · {replay.stats.merged} merged{/if}</p>
        <h3>Bins</h3><p>{Object.entries(replay.stats.per_bin).map(([name, count]) => `${name}: ${count}`).join(' · ') || 'No decisions'}</p>
        <h3>Reject reasons</h3><p>{Object.entries(replay.stats.rejected_reasons).map(([name, count]) => `${name}: ${count}`).join(' · ') || 'None'}</p>
        <label>Filter decisions<input type="search" bind:value={filter} /></label><label class="check"><input type="checkbox" bind:checked={rejectedOnly} /> Show only rejected</label>
        {#if visible.length === 0}<p>No matching decisions.</p>{:else}<div class="table-wrap"><table><thead><tr><th>Frame</th><th>Object</th><th>Class</th><th>Bin</th><th>Confidence</th><th>Agreement</th><th>Frames seen</th><th>Reason</th></tr></thead><tbody>{#each visible as d}<tr><td>{d.frame_index}</td><td>{d.track_id}</td><td>{d.class_name ?? 'Unknown'}</td><td>{d.bin}</td><td>{percent(d.confidence)}</td><td>{percent(d.agreement)}</td><td>{d.frames_seen}</td><td>{d.reason || '—'}</td></tr>{/each}</tbody></table></div>{/if}
      {/if}
    </Card>
  </div>
  <Card title="Policy" description="Rules used to turn detections into sorting decisions.">
    {#if policyError}<Notice tone="danger"><p>{policyError}</p></Notice>{/if}
    {#if !policy}{#if !policyError}<p role="status">Loading policy...</p>{:else}<Button variant="secondary" onclick={loadPolicy}>Retry</Button>{/if}{:else}
      {#if status?.running}<Notice tone="warning"><p>Stop live sorting to edit the policy.</p></Notice>{/if}
      <fieldset disabled={status?.running || saving}>
        <h3>Bins by class</h3><p class="help">A class that is not listed goes to the reject bin.</p>
        {#each CLASS_NAMES as cls}<label><ClassChip className={cls} /><input type="text" bind:value={policy.bins[cls]} /></label>{/each}
        <label>Reject bin<input type="text" bind:value={policy.reject_bin} /><span class="help">Objects that fail the rules go here, and the reason is logged.</span></label>
        <label>Trigger<select bind:value={policy.trigger}><option value="immediate">Immediate</option><option value="line">Line</option><option value="zone">Zone</option></select><span class="help">Decide when enough frames are seen, a line is crossed, or the object enters a rectangle.</span></label>
        {#if policy.trigger === 'line'}
          <label>Line axis<select bind:value={policy.line_axis}><option value="y">Y (horizontal)</option><option value="x">X (vertical)</option></select><span class="help">Y is a horizontal line; X is vertical.</span></label>
          <label>Line position: {policy.line_position}<input type="range" min="0" max="1" step="0.01" bind:value={policy.line_position} /><span class="help">Fraction of image height or width.</span></label>
          <label>Direction<select bind:value={policy.line_direction}><option value="any">Any</option><option value="positive">Positive</option><option value="negative">Negative</option></select><span class="help">Positive means increasing X or Y.</span></label>
        {:else if policy.trigger === 'zone'}
          <div class="zone"><span>Zone coordinates</span>{#each ['x1', 'y1', 'x2', 'y2'] as name, i}<label>{name}<input type="number" min="0" max="1" step="0.01" bind:value={policy.zone[i]} /></label>{/each}<p class="help">Rectangle corners as fractions of the image.</p></div>
        {/if}
        {#if policy.trigger !== 'immediate'}<svg class="preview" viewBox="0 0 160 90" role="img" aria-label="Trigger preview on a 16 by 9 frame"><rect x="0.5" y="0.5" width="159" height="89" fill="var(--app)" stroke="var(--rule)" />{#if policy.trigger === 'line'}<line x1={policy.line_axis === 'x' ? policy.line_position * 160 : 0} x2={policy.line_axis === 'x' ? policy.line_position * 160 : 160} y1={policy.line_axis === 'y' ? policy.line_position * 90 : 0} y2={policy.line_axis === 'y' ? policy.line_position * 90 : 90} stroke="var(--accent-strong)" stroke-width="2" />{:else}<rect x={policy.zone[0] * 160} y={policy.zone[1] * 90} width={Math.max(0, (policy.zone[2] - policy.zone[0]) * 160)} height={Math.max(0, (policy.zone[3] - policy.zone[1]) * 90)} fill="var(--accent-subtle)" stroke="var(--accent-strong)" />{/if}</svg>{/if}
        {#each numbers as field}<label>{field.label}<input type="number" min={field.min} max={'max' in field ? field.max : undefined} step={field.step} bind:value={policy[field.key]} /><span class="help">{field.help}</span></label>{/each}
        <label>Minimum confidence: {policy.min_confidence}<input type="range" min="0" max="1" step="0.01" bind:value={policy.min_confidence} /><span class="help">The winning class needs this mean confidence over the frames.</span></label>
        <label>Minimum agreement: {policy.min_agreement}<input type="range" min="0" max="1" step="0.01" bind:value={policy.min_agreement} /><span class="help">The winning class needs this share of confidence votes.</span></label>
        {#if problems.length}<ul class="errors">{#each problems as problem}<li>{problem}</li>{/each}</ul>{/if}
        <div class="actions"><Button variant="secondary" onclick={reset}>Reset to defaults</Button><Button disabled={!dirty || problems.length > 0} busy={saving} onclick={save}>Save policy</Button><span class="help">{dirty ? 'Unsaved changes' : 'Saved'}</span></div>
      </fieldset>
    {/if}
  </Card>
</div>
<style>
  .layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: var(--space-4); align-items: start; }
  .column { display: grid; gap: var(--space-4); min-width: 0; }
  .live-head, .actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--space-3); margin: var(--space-3) 0; }
  h3 { font-size: var(--text-small); margin: var(--space-4) 0 var(--space-2); }
  .help { color: var(--ink-soft); font-size: var(--text-micro); line-height: 1.5; }
  .bars, .feed ol { list-style: none; padding: 0; margin: 0; }
  .bars li { margin: var(--space-2) 0; }.bar-label { display:flex; justify-content:space-between; gap:1rem; overflow-wrap:anywhere; font-size:var(--text-small); }.track { height: 0.5rem; background: var(--app); border-radius: 1rem; overflow:hidden; }.bar { height:100%; background:var(--accent-strong); }.bar.reject { background:var(--destructive); }
  .feed { height: 16rem; overflow-y:auto; background:var(--app); border-radius:var(--radius-control); padding:var(--space-3); }.feed li { display:flex; flex-wrap:wrap; align-items:center; gap:var(--space-2); padding:var(--space-2) 0; border-bottom:1px solid var(--rule); font-size:var(--text-small); overflow-wrap:anywhere; }.mono { font-family:var(--font-mono); font-size:var(--text-micro); }.rejected { color:var(--destructive); font-weight:600; }
  fieldset { border:0; padding:0; margin:0; min-width:0; } label { display:grid; gap:var(--space-1); margin:var(--space-3) 0; font-size:var(--text-small); font-weight:600; min-width:0; } input:not([type=checkbox]):not([type=range]), select { width:100%; min-width:0; min-height:44px; padding:0.5rem; border:1px solid var(--rule); border-radius:var(--radius-control); background:var(--surface); color:var(--ink); font:inherit; } input[type=range] { width:100%; min-height:44px; accent-color:var(--accent-strong); }.check { display:flex; align-items:center; gap:var(--space-2); font-weight:400; }.check input { width: 1.25rem; height: 1.25rem; }.zone { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:0 var(--space-2); }.zone > span,.zone > p { grid-column:1/-1; }.preview { display:block; width:100%; max-width:20rem; border-radius:var(--radius-control); }.errors { color:var(--destructive); font-size:var(--text-small); }.summary { margin-top:var(--space-4); font-weight:600; }.table-wrap { max-width:100%; overflow-x:auto; } table { border-collapse:collapse; font-size:var(--text-small); } th,td { text-align:left; padding:0.5rem; border-bottom:1px solid var(--rule); white-space:nowrap; }
  @media (max-width: 899px) { .layout { grid-template-columns:minmax(0,1fr); } }
</style>
