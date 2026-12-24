<script lang="ts">
	import { onMount, onDestroy } from 'svelte';
	import { apiFetch } from '$lib/api';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { QrCode, Copy, RefreshCw, Trash2, Smartphone, ExternalLink } from '@lucide/svelte';

	let cameraName = $state('Mobile Store Camera');
	let lanIp = $state('');
	let candidateDetails = $state<{ ip: string; is_virtual: boolean }[]>([]);
	let warnings = $state<string[]>([]);
	let useHttps = $state(false);
	let loading = $state(false);
	let copied = $state(false);

	let activePairing = $state<{
		token: string;
		session_id: string;
		camera_id: string;
		pairing_url: string;
		qr_code: string;
		expires_at: number;
	} | null>(null);
	let remainingSec = $state(0);
	let sessions = $state<any[]>([]);
	let timer: ReturnType<typeof setInterval> | null = null;

	async function loadInitial() {
		try {
			const [ipRes, sessRes] = await Promise.all([
				apiFetch('/api/pairing/lan-ip'),
				apiFetch('/api/pairing/sessions')
			]);
			if (ipRes.ok) {
				const d = await ipRes.json();
				candidateDetails = d.candidate_details || (d.candidates || []).map((ip: string) => ({ ip, is_virtual: false }));
				if (!lanIp) {
					lanIp = d.lan_ip || '';
				}
				warnings = d.warnings || [];
			}
			if (sessRes.ok) {
				const d = await sessRes.json();
				sessions = d.sessions || [];
			}
		} catch {
			// silent
		}
	}

	async function generateQR() {
		loading = true;
		try {
			const res = await apiFetch('/api/pairing/create', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					camera_name: cameraName,
					lan_ip: lanIp || null,
					use_https: useHttps,
					frontend_port: Number(window.location.port) || 5173
				})
			});
			if (res.ok) {
				activePairing = await res.json();
				remainingSec = Math.max(0, Math.round((activePairing!.expires_at * 1000 - Date.now()) / 1000));
				await loadInitial();
			}
		} finally {
			loading = false;
		}
	}

	async function cancelPairing(token: string) {
		await apiFetch(`/api/pairing/${token}`, { method: 'DELETE' });
		if (activePairing?.token === token) {
			activePairing = null;
		}
		await loadInitial();
	}

	function copyUrl() {
		if (!activePairing) return;
		navigator.clipboard.writeText(activePairing.pairing_url);
		copied = true;
		setTimeout(() => (copied = false), 2000);
	}

	onMount(() => {
		loadInitial();
		timer = setInterval(() => {
			if (activePairing) {
				remainingSec = Math.max(0, Math.round((activePairing.expires_at * 1000 - Date.now()) / 1000));
			}
			loadInitial();
		}, 3000);
	});

	onDestroy(() => {
		if (timer) clearInterval(timer);
	});
</script>

<svelte:head>
	<title>Wireless Camera Pairing · Edge Vision</title>
</svelte:head>

<div class="mx-auto max-w-4xl space-y-6 p-6">
	<div>
		<h1 class="text-2xl font-semibold tracking-tight">Wireless Mobile Camera Pairing</h1>
		<p class="text-sm text-muted-foreground">
			Pair an Android or iPhone browser as a live WebRTC camera over local Wi-Fi — no mobile app required.
		</p>
	</div>

	<div class="grid gap-6 md:grid-cols-2">
		<Card.Root>
			<Card.Header>
				<Card.Title class="flex items-center gap-2 text-base">
					<QrCode class="size-4" />
					Generate Pairing QR Code
				</Card.Title>
			</Card.Header>
			<Card.Content class="space-y-4">
				<div class="space-y-1.5">
					<label for="cam-name" class="text-xs font-medium">Camera Name</label>
					<Input id="cam-name" bind:value={cameraName} placeholder="e.g. Entrance Phone" />
				</div>
				<div class="space-y-1.5">
					<label for="lan-ip" class="text-xs font-medium">Laptop LAN IP (for Phone)</label>
					<Input id="lan-ip" bind:value={lanIp} placeholder="192.168.1.x" />
					{#if candidateDetails.length > 0}
						<div class="flex flex-wrap gap-1.5 pt-1">
							{#each candidateDetails as c (c.ip)}
								<button
									type="button"
									onclick={() => (lanIp = c.ip)}
									class="rounded border px-2 py-0.5 text-[11px] transition-colors {lanIp === c.ip
										? 'border-primary bg-primary/10 text-primary font-medium'
										: 'border-border text-muted-foreground hover:bg-muted'}"
								>
									{c.ip}{c.is_virtual ? ' (virtual)' : ''}
								</button>
							{/each}
						</div>
					{/if}
				</div>
				<label class="flex items-center gap-2 text-xs text-muted-foreground cursor-pointer">
					<input type="checkbox" bind:checked={useHttps} />
					Use HTTPS URL (recommended for iOS/Android camera permissions)
				</label>
				{#if warnings.length > 0}
					<div class="space-y-1 rounded-md border border-amber-500/30 bg-amber-500/10 p-2.5 text-[11px] text-amber-700 dark:text-amber-300">
						{#each warnings as w}
							<p>{w}</p>
						{/each}
						<p class="opacity-80">Ensure Windows Firewall allows inbound TCP ports 5173 and 8000 on Private Wi-Fi.</p>
					</div>
				{/if}
				<Button onclick={generateQR} disabled={loading} class="w-full">
					<RefreshCw class="mr-2 size-4" />
					{loading ? 'Generating...' : activePairing ? 'Regenerate QR Code' : 'Generate QR Code'}
				</Button>
			</Card.Content>
		</Card.Root>

		<Card.Root>
			<Card.Header>
				<Card.Title class="text-base">Scan with Phone Camera</Card.Title>
			</Card.Header>
			<Card.Content class="flex flex-col items-center justify-center space-y-3">
				{#if activePairing}
					<img src={activePairing.qr_code} alt="Pairing QR Code" class="size-48 rounded-lg border bg-white p-2" />
					<p class="text-xs text-muted-foreground">
						Expires in <span class="font-semibold text-foreground">{remainingSec}s</span> · Single-use token
					</p>
					<div class="flex w-full gap-2">
						<Input readonly value={activePairing.pairing_url} class="text-xs" />
						<Button variant="outline" size="sm" onclick={copyUrl}>
							<Copy class="size-3.5" />
							{copied ? 'Copied' : 'Copy'}
						</Button>
					</div>
					<Button variant="ghost" size="sm" onclick={() => cancelPairing(activePairing!.token)}>
						Cancel Pairing
					</Button>
				{:else}
					<div class="flex h-48 flex-col items-center justify-center text-center text-xs text-muted-foreground">
						<Smartphone class="mb-2 size-8 opacity-40" />
						Click "Generate QR Code" to pair a mobile phone.
					</div>
				{/if}
			</Card.Content>
		</Card.Root>
	</div>

	<Card.Root>
		<Card.Header>
			<Card.Title class="text-base">Paired Mobile Cameras</Card.Title>
		</Card.Header>
		<Card.Content>
			{#if sessions.length === 0}
				<p class="text-sm text-muted-foreground">No pairing sessions created yet.</p>
			{:else}
				<div class="space-y-2">
					{#each sessions as s (s.session_id)}
						<div class="flex items-center justify-between rounded-lg border px-3 py-2 text-sm">
							<div>
								<p class="font-medium">{s.camera_name}</p>
								<p class="text-xs text-muted-foreground">
									ID: {s.camera_id} · Status: {s.webrtc_connected ? 'WebRTC Connected' : s.status}
								</p>
							</div>
							<div class="flex items-center gap-2">
								{#if s.status === 'redeemed' || s.webrtc_connected}
									<a href={`/livestream/${s.camera_id}`} class="inline-flex items-center gap-1 text-xs text-primary underline">
										View Stream <ExternalLink class="size-3" />
									</a>
								{/if}
								<Button variant="ghost" size="icon" onclick={() => cancelPairing(s.token)} title="Disconnect">
									<Trash2 class="size-4 text-destructive" />
								</Button>
							</div>
						</div>
					{/each}
				</div>
			{/if}
		</Card.Content>
	</Card.Root>
</div>

