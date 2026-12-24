<script lang="ts">
	import { page } from '$app/stores';
	import { API_URL } from '$lib/api';
	import { onMount, onDestroy } from 'svelte';
	import { Button } from '$lib/components/ui/button/index.js';

	const token = $derived($page.params.token);

	let status = $state<'checking' | 'ready' | 'connecting' | 'streaming' | 'stopped' | 'error'>('checking');
	let cameraName = $state('Mobile Camera');
	let errorMsg = $state<string | null>(null);
	let facingMode = $state<'environment' | 'user'>('environment');
	let resolution = $state<'640x360' | '640x480'>('640x360');
	let activeTracks = $state(0);
	let analysisState = $state('waiting');

	let videoEl: HTMLVideoElement | undefined = $state();
	let stream: MediaStream | null = null;
	let pc: RTCPeerConnection | null = null;
	let ws: WebSocket | null = null;
	let statsTimer: ReturnType<typeof setInterval> | null = null;

	onMount(async () => {
		try {
			const res = await fetch(`${API_URL}/api/pairing/${token}/info`);
			if (!res.ok) {
				status = 'error';
				errorMsg = 'Invalid or unknown pairing QR code.';
				return;
			}
			const info = await res.json();
			cameraName = info.camera_name || 'Mobile Camera';
			if (info.status !== 'pending') {
				status = 'error';
				errorMsg = `This pairing link is ${info.status}. Please generate a new QR code on the dashboard.`;
				return;
			}
			status = 'ready';
			// Automatically prompt for camera permission right after opening the QR link
			setTimeout(() => {
				if (status === 'ready') startCamera();
			}, 300);
		} catch {
			status = 'error';
			errorMsg = 'Could not reach Edge Vision server on local Wi-Fi.';
		}
	});

	async function startCamera() {
		errorMsg = null;
		status = 'connecting';
		try {
			if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
				throw new Error(
					'Camera API unavailable. Mobile browsers require HTTPS (or localhost) for camera access.'
				);
			}

			const [w, h] = resolution.split('x').map(Number);
			// Request video ONLY (never microphone)
			stream = await navigator.mediaDevices.getUserMedia({
				video: {
					facingMode: { ideal: facingMode },
					width: { ideal: w },
					height: { ideal: h },
					frameRate: { ideal: 15, max: 15 }
				},
				audio: false
			});

			if (videoEl) {
				videoEl.srcObject = stream;
				await videoEl.play();
			}

			// Atomically redeem pairing token
			const redeemRes = await fetch(`${API_URL}/api/pairing/${token}/redeem`, {
				method: 'POST'
			});
			if (!redeemRes.ok) {
				const err = await redeemRes.json().catch(() => ({}));
				throw new Error(err.detail || 'Pairing token rejected or expired.');
			}
			const { session_id } = await redeemRes.json();

			const wsProto = API_URL.startsWith('https') ? 'wss' : 'ws';
			const wsHost = API_URL.replace(/^https?:\/\//, '');
			ws = new WebSocket(`${wsProto}://${wsHost}/api/pairing/ws/${session_id}`);

			pc = new RTCPeerConnection();
			for (const track of stream.getVideoTracks()) {
				pc.addTrack(track, stream);
			}

			ws.onopen = async () => {
				if (!pc || !ws) return;
				const offer = await pc.createOffer();
				await pc.setLocalDescription(offer);
				ws.send(JSON.stringify({ type: 'offer', sdp: offer.sdp }));
			};

			ws.onmessage = async (ev) => {
				const msg = JSON.parse(ev.data);
				if (msg.type === 'answer' && pc) {
					await pc.setRemoteDescription(new RTCSessionDescription({ type: 'answer', sdp: msg.sdp }));
					status = 'streaming';
					statsTimer = setInterval(() => {
						if (ws && ws.readyState === WebSocket.OPEN) {
							ws.send(JSON.stringify({ type: 'ping' }));
						}
					}, 2000);
				} else if (msg.type === 'stats') {
					activeTracks = msg.active_tracks ?? 0;
					analysisState = msg.analysis_state ?? 'active';
				}
			};

			ws.onerror = () => {
				errorMsg = 'WebSocket signaling error. Check local Wi-Fi and HTTPS trust.';
				stopCamera();
			};
			ws.onclose = () => {
				if (status === 'streaming') {
					status = 'stopped';
				}
			};
		} catch (err: any) {
			status = 'error';
			if (err?.name === 'NotAllowedError') {
				errorMsg = 'Camera permission denied. Allow camera access in your browser site settings and tap Retry.';
			} else if (err?.name === 'NotReadableError') {
				errorMsg = 'Camera is busy or being used by another app. Close other camera apps and retry.';
			} else {
				errorMsg = err?.message || 'Failed to start camera.';
			}
			stopCamera(false);
		}
	}

	function stopCamera(setStopped = true) {
		if (statsTimer) {
			clearInterval(statsTimer);
			statsTimer = null;
		}
		if (ws) {
			ws.close();
			ws = null;
		}
		if (pc) {
			pc.close();
			pc = null;
		}
		if (stream) {
			stream.getTracks().forEach((t) => t.stop());
			stream = null;
		}
		if (setStopped) {
			status = 'stopped';
		}
	}

	onDestroy(() => stopCamera(false));
</script>

<svelte:head>
	<title>Mobile Camera · Edge Vision Store Monitoring System</title>
</svelte:head>

<div class="flex min-h-svh flex-col bg-zinc-950 p-4 text-zinc-100">
	<header class="mb-4 flex items-center justify-between border-b border-zinc-800 pb-3">
		<div>
			<h1 class="text-base font-semibold">Edge Vision Mobile Camera</h1>
			<p class="text-xs text-zinc-400">{cameraName}</p>
		</div>
		<span
			class="rounded-full px-2.5 py-1 text-xs font-medium {status === 'streaming'
				? 'bg-emerald-500/20 text-emerald-400'
				: status === 'error'
					? 'bg-red-500/20 text-red-400'
					: 'bg-zinc-800 text-zinc-300'}"
		>
			{status === 'streaming' ? '● LIVE TRANSMITTING' : status.toUpperCase()}
		</span>
	</header>

	{#if errorMsg}
		<div class="mb-4 rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-300">
			{errorMsg}
		</div>
	{/if}

	<div class="relative mb-4 aspect-video w-full overflow-hidden rounded-xl border border-zinc-800 bg-black">
		<!-- svelte-ignore a11y_media_has_caption -->
		<video bind:this={videoEl} autoplay playsinline muted class="h-full w-full object-cover"></video>
		{#if status !== 'streaming'}
			<div class="absolute inset-0 flex items-center justify-center bg-black/60 text-xs text-zinc-400">
				Camera preview appears here after granting permission
			</div>
		{/if}
	</div>

	<div class="mb-4 grid grid-cols-2 gap-3 text-xs">
		<label class="space-y-1">
			<span class="text-zinc-400">Camera</span>
			<select
				bind:value={facingMode}
				disabled={status === 'streaming'}
				class="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-zinc-100"
			>
				<option value="environment">Rear Camera</option>
				<option value="user">Front Camera</option>
			</select>
		</label>
		<label class="space-y-1">
			<span class="text-zinc-400">Resolution</span>
			<select
				bind:value={resolution}
				disabled={status === 'streaming'}
				class="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-zinc-100"
			>
				<option value="640x360">640×360 (Low CPU)</option>
				<option value="640x480">640×480 (Balanced)</option>
			</select>
		</label>
	</div>

	<div class="flex gap-3">
		{#if status === 'streaming'}
			<Button onclick={() => stopCamera(true)} variant="destructive" class="w-full">
				Stop Camera
			</Button>
		{:else}
			<Button
				onclick={startCamera}
				disabled={status === 'checking' || status === 'connecting' || status === 'error'}
				class="w-full bg-emerald-600 text-white hover:bg-emerald-500"
			>
				{status === 'connecting' ? 'Connecting...' : 'Start Camera (Video Only)'}
			</Button>
		{/if}
	</div>

	{#if status === 'streaming'}
		<div class="mt-4 rounded-lg border border-zinc-800 bg-zinc-900/60 p-3 text-xs text-zinc-300">
			<p>AI State: <span class="font-semibold text-emerald-400">{analysisState}</span></p>
			<p>Tracked People in View: <span class="font-semibold">{activeTracks}</span></p>
			<p class="mt-1 text-[11px] text-zinc-500">
				Keep this browser tab open and screen awake for continuous monitoring.
			</p>
		</div>
	{/if}
</div>

