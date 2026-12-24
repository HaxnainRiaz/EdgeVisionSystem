<script lang="ts">
	import { onMount } from 'svelte';
	import { apiFetch } from '$lib/api';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { RefreshCw, Upload, FlaskConical, CheckCircle2, XCircle, AlertTriangle } from '@lucide/svelte';

	let loading = $state(false);
	let modeInfo = $state<{ mode: string; transaction_count: number; analytics_note: string } | null>(null);
	let recon = $state<any>(null);
	let intel = $state<{ product_activity: { tracked_objects: number; pending_removals: number }; cash_counter: { tracked_counters: number; open_drawers: number; unattended_counters: number } } | null>(null);
	let transactions = $state<any[]>([]);
	let events = $state<any[]>([]);
	let filterType = $state('');
	let filterReview = $state('');
	let statusMsg = $state<string | null>(null);

	async function loadAll() {
		loading = true;
		try {
			const params = new URLSearchParams();
			if (filterType) params.set('event_type', filterType);
			if (filterReview) params.set('review_status', filterReview);
			const [mRes, rRes, iRes, tRes, eRes] = await Promise.all([
				apiFetch('/api/pos/mode'),
				apiFetch('/api/pos/reconciliation'),
				apiFetch('/api/pos/intelligence/summary'),
				apiFetch('/api/pos/transactions?limit=50'),
				apiFetch(`/api/pos/events?limit=50&${params.toString()}`)
			]);
			if (mRes.ok) modeInfo = await mRes.json();
			if (rRes.ok) recon = await rRes.json();
			if (iRes.ok) intel = await iRes.json();
			if (tRes.ok) transactions = (await tRes.json()).transactions || [];
			if (eRes.ok) events = (await eRes.json()).events || [];
		} finally {
			loading = false;
		}
	}

	async function simulateTransactions() {
		statusMsg = null;
		const res = await apiFetch('/api/pos/simulate?count=5', { method: 'POST' });
		if (res.ok) {
			const d = await res.json();
			statusMsg = `Generated ${d.simulated} mock POS transactions (labeled source='mock_simulator').`;
			await loadAll();
		}
	}

	async function handleCsvUpload(ev: Event) {
		const input = ev.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		if (!file) return;
		const form = new FormData();
		form.append('file', file);
		const res = await apiFetch('/api/pos/import-csv', { method: 'POST', body: form });
		if (res.ok) {
			const d = await res.json();
			statusMsg = `Imported ${d.imported} CSV transactions (${d.errors?.length || 0} row errors).`;
			await loadAll();
		} else {
			statusMsg = 'Failed to import CSV file.';
		}
		input.value = '';
	}

	async function reviewEvent(eventId: string, reviewStatus: 'confirmed' | 'dismissed' | 'unreviewed') {
		const res = await apiFetch(`/api/pos/events/${eventId}/review`, {
			method: 'PATCH',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ review_status: reviewStatus })
		});
		if (res.ok) {
			await loadAll();
		}
	}

	function fmtTime(ts: number) {
		return new Date(ts * 1000).toLocaleString();
	}

	onMount(loadAll);
</script>

<svelte:head>
	<title>POS &amp; Events · Edge Vision</title>
</svelte:head>

<div class="mx-auto max-w-6xl space-y-6 p-6">
	<div class="flex flex-wrap items-center justify-between gap-4">
		<div>
			<h1 class="text-2xl font-semibold tracking-tight">POS Integration &amp; Event Review</h1>
			<p class="text-sm text-muted-foreground">
				Correlate observed counter activity with recorded POS transactions. Unmatched events are reviewable alerts, never automatic theft accusations.
			</p>
		</div>
		<div class="flex flex-wrap items-center gap-2">
			<label class="inline-flex cursor-pointer items-center gap-2 rounded-md border bg-background px-3 py-2 text-xs font-medium hover:bg-muted">
				<Upload class="size-3.5" />
				Import CSV
				<input type="file" accept=".csv" class="hidden" onchange={handleCsvUpload} />
			</label>
			<Button variant="outline" size="sm" onclick={simulateTransactions}>
				<FlaskConical class="mr-1.5 size-3.5" />
				Simulate Mock POS (5)
			</Button>
			<Button variant="outline" size="sm" onclick={loadAll} disabled={loading}>
				<RefreshCw class="mr-1.5 size-3.5" />
				Refresh
			</Button>
		</div>
	</div>

	{#if statusMsg}
		<div class="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-700 dark:text-emerald-300">
			{statusMsg}
		</div>
	{/if}

	<div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
		<Card.Root>
			<Card.Header class="pb-2">
				<Card.Title class="text-xs font-medium text-muted-foreground">Operating Mode</Card.Title>
			</Card.Header>
			<Card.Content>
				<p class="text-lg font-semibold uppercase">{modeInfo?.mode === 'cctv_plus_pos' ? 'CCTV + POS' : 'CCTV Only'}</p>
				<p class="text-[11px] text-muted-foreground">{modeInfo?.analytics_note || 'Loading...'}</p>
			</Card.Content>
		</Card.Root>
		<Card.Root>
			<Card.Header class="pb-2">
				<Card.Title class="text-xs font-medium text-muted-foreground">Matched Events</Card.Title>
			</Card.Header>
			<Card.Content>
				<p class="text-2xl font-semibold text-emerald-600">{recon?.matched_events ?? 0}</p>
			</Card.Content>
		</Card.Root>
		<Card.Root>
			<Card.Header class="pb-2">
				<Card.Title class="text-xs font-medium text-muted-foreground">Unmatched (Needs Review)</Card.Title>
			</Card.Header>
			<Card.Content>
				<p class="text-2xl font-semibold text-amber-600">{recon?.unmatched_events ?? 0}</p>
			</Card.Content>
		</Card.Root>
		<Card.Root>
			<Card.Header class="pb-2">
				<Card.Title class="text-xs font-medium text-muted-foreground">Unknown Outcomes</Card.Title>
			</Card.Header>
			<Card.Content>
				<p class="text-2xl font-semibold">{recon?.unknown_outcome_events ?? 0}</p>
				<p class="text-[11px] text-muted-foreground">No POS data linked</p>
			</Card.Content>
		</Card.Root>
	</div>

	<div class="grid gap-4 sm:grid-cols-2">
		<Card.Root>
			<Card.Header class="pb-2">
				<Card.Title class="text-sm font-medium">Product Activity Engine</Card.Title>
			</Card.Header>
			<Card.Content class="flex items-center justify-between text-xs">
				<div>
					<p class="text-muted-foreground">Tracked Objects</p>
					<p class="text-xl font-semibold">{intel?.product_activity?.tracked_objects ?? 0}</p>
				</div>
				<div>
					<p class="text-muted-foreground">Pending Shelf Removals</p>
					<p class="text-xl font-semibold text-amber-600">{intel?.product_activity?.pending_removals ?? 0}</p>
				</div>
			</Card.Content>
		</Card.Root>
		<Card.Root>
			<Card.Header class="pb-2">
				<Card.Title class="text-sm font-medium">Cash-Counter Status</Card.Title>
			</Card.Header>
			<Card.Content class="flex items-center justify-between text-xs">
				<div>
					<p class="text-muted-foreground">Tracked Counters</p>
					<p class="text-xl font-semibold">{intel?.cash_counter?.tracked_counters ?? 0}</p>
				</div>
				<div>
					<p class="text-muted-foreground">Open Drawers</p>
					<p class="text-xl font-semibold text-amber-600">{intel?.cash_counter?.open_drawers ?? 0}</p>
				</div>
				<div>
					<p class="text-muted-foreground">Unattended</p>
					<p class="text-xl font-semibold">{intel?.cash_counter?.unattended_counters ?? 0}</p>
				</div>
			</Card.Content>
		</Card.Root>
	</div>

	<Card.Root>
		<Card.Header class="flex flex-row flex-wrap items-center justify-between gap-3">
			<Card.Title class="text-base">Structured Retail Events ({events.length})</Card.Title>
			<div class="flex gap-2">
				<select bind:value={filterType} onchange={loadAll} class="rounded-md border bg-background px-2.5 py-1.5 text-xs">
					<option value="">All event types</option>
					<option value="person_entered">person_entered</option>
					<option value="person_exited">person_exited</option>
					<option value="visit_started">visit_started</option>
					<option value="visit_completed">visit_completed</option>
					<option value="queue_joined">queue_joined</option>
					<option value="queue_left">queue_left</option>
					<option value="counter_occupied">counter_occupied</option>
					<option value="checkout_interaction">checkout_interaction</option>
					<option value="restricted_zone_entry">restricted_zone_entry</option>
				</select>
				<select bind:value={filterReview} onchange={loadAll} class="rounded-md border bg-background px-2.5 py-1.5 text-xs">
					<option value="">All review statuses</option>
					<option value="unreviewed">Unreviewed</option>
					<option value="confirmed">Confirmed</option>
					<option value="dismissed">Dismissed</option>
				</select>
			</div>
		</Card.Header>
		<Card.Content>
			{#if events.length === 0}
				<p class="py-6 text-center text-sm text-muted-foreground">
					No structured events recorded yet. Live streams and processed videos populate this timeline automatically.
				</p>
			{:else}
				<div class="overflow-x-auto">
					<table class="w-full text-left text-xs">
						<thead class="border-b text-muted-foreground">
							<tr>
								<th class="py-2 pr-3">Time</th>
								<th class="py-2 pr-3">Event</th>
								<th class="py-2 pr-3">Camera / Zone</th>
								<th class="py-2 pr-3">Fact Level</th>
								<th class="py-2 pr-3">Review</th>
								<th class="py-2">Actions</th>
							</tr>
						</thead>
						<tbody class="divide-y">
							{#each events as ev (ev.event_id)}
								<tr>
									<td class="py-2 pr-3 whitespace-nowrap">{fmtTime(ev.timestamp)}</td>
									<td class="py-2 pr-3 font-medium">{ev.event_type}</td>
									<td class="py-2 pr-3 text-muted-foreground">{ev.camera_id}{ev.zone_id ? ` / ${ev.zone_id}` : ''}</td>
									<td class="py-2 pr-3">
										<span class="rounded bg-muted px-1.5 py-0.5 text-[10px] uppercase">{ev.fact_level}</span>
									</td>
									<td class="py-2 pr-3">
										{#if ev.review_status === 'confirmed'}
											<span class="inline-flex items-center gap-1 text-emerald-600"><CheckCircle2 class="size-3.5" /> confirmed</span>
										{:else if ev.review_status === 'dismissed'}
											<span class="inline-flex items-center gap-1 text-muted-foreground"><XCircle class="size-3.5" /> dismissed</span>
										{:else}
											<span class="inline-flex items-center gap-1 text-amber-600"><AlertTriangle class="size-3.5" /> unreviewed</span>
										{/if}
									</td>
									<td class="py-2 whitespace-nowrap">
										<div class="flex gap-1">
											<Button variant="ghost" size="sm" onclick={() => reviewEvent(ev.event_id, 'confirmed')}>Confirm</Button>
											<Button variant="ghost" size="sm" onclick={() => reviewEvent(ev.event_id, 'dismissed')}>Dismiss</Button>
										</div>
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{/if}
		</Card.Content>
	</Card.Root>

	<Card.Root>
		<Card.Header>
			<Card.Title class="text-base">POS Transactions ({transactions.length})</Card.Title>
		</Card.Header>
		<Card.Content>
			{#if transactions.length === 0}
				<p class="py-4 text-center text-sm text-muted-foreground">
					No POS transactions loaded yet. Import a CSV or use "Simulate Mock POS (5)" for local testing.
				</p>
			{:else}
				<div class="overflow-x-auto">
					<table class="w-full text-left text-xs">
						<thead class="border-b text-muted-foreground">
							<tr>
								<th class="py-2 pr-3">Time</th>
								<th class="py-2 pr-3">Transaction ID</th>
								<th class="py-2 pr-3">Amount</th>
								<th class="py-2 pr-3">Payment</th>
								<th class="py-2 pr-3">Drawer</th>
								<th class="py-2">Source</th>
							</tr>
						</thead>
						<tbody class="divide-y">
							{#each transactions as tx (tx.transaction_id)}
								<tr>
									<td class="py-2 pr-3 whitespace-nowrap">{fmtTime(tx.timestamp)}</td>
									<td class="py-2 pr-3 font-mono">{tx.transaction_id}</td>
									<td class="py-2 pr-3">{tx.amount != null ? `${tx.currency} ${Number(tx.amount).toFixed(2)}` : '—'}</td>
									<td class="py-2 pr-3">{tx.payment_type || '—'}</td>
									<td class="py-2 pr-3">{tx.drawer_opened ? 'Opened' : 'Closed'}</td>
									<td class="py-2">
										<span class="rounded bg-muted px-1.5 py-0.5 text-[10px]">{tx.source}</span>
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{/if}
		</Card.Content>
	</Card.Root>
</div>
