<script lang="ts">
	import { enhance } from '$app/forms';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Eye, EyeOff } from '@lucide/svelte';
	import Echo from '$lib/components/svg/echo.svelte';

	let { form, data } = $props();

	let showPassword = $state(false);
	let loading = $state(false);
	let email = $state('');
	let password = $state('');

	$effect(() => {
		if (form?.email) {
			email = form.email;
		}
	});

	function fillDemoCredentials() {
		email = 'demo@edgevision.local';
		password = 'DemoUser123!';
	}
</script>

<svelte:head>
	<title>Login · Edge Vision Store Monitoring System</title>
</svelte:head>

<div class="flex min-h-svh flex-col">
	<!-- Logo -->
	<div class="p-6">
		<Echo class="size-6" />
	</div>

	<!-- Form centered -->
	<div class="flex flex-1 items-center justify-center px-6 pb-20">
		<div class="w-full max-w-md space-y-6">
			<div class="space-y-1 text-center">
				<h1 class="text-2xl font-semibold">Edge Vision Store Monitoring System</h1>
				<p class="text-sm text-muted-foreground">Sign in to your local monitoring dashboard</p>
			</div>

			{#if form?.error}
				<p class="rounded-lg bg-destructive/10 px-4 py-2 text-center text-sm text-destructive">
					{form.error}
				</p>
			{/if}

			<form
				method="POST"
				class="space-y-4"
				use:enhance={() => {
					loading = true;
					return async ({ update }) => {
						loading = false;
						await update();
					};
				}}
			>
				<div class="space-y-2">
					<label for="email" class="text-sm font-semibold cursor-pointer">Email</label>
					<Input
						id="email"
						name="email"
						type="email"
						placeholder="Enter Your Email"
						bind:value={email}
						class="rounded-none border-0 border-b border-border bg-transparent px-0 shadow-none placeholder:text-muted-foreground focus-visible:border-foreground focus-visible:ring-0 dark:bg-transparent cursor-text"
					/>
				</div>

				<div class="space-y-2">
					<label for="password" class="text-sm font-semibold cursor-pointer">Password</label>
					<div class="relative">
						<Input
							id="password"
							name="password"
							type={showPassword ? 'text' : 'password'}
							placeholder="Enter Your Password"
							bind:value={password}
							class="rounded-none border-0 border-b border-border bg-transparent px-0 pr-8 shadow-none placeholder:text-muted-foreground focus-visible:border-foreground focus-visible:ring-0 dark:bg-transparent"
						/>
						<button
							type="button"
							class="absolute top-1/2 right-0 -translate-y-1/2 text-muted-foreground hover:text-foreground cursor-pointer"
							onclick={() => (showPassword = !showPassword)}
						>
							{#if showPassword}
								<Eye class="size-4" />
							{:else}
								<EyeOff class="size-4" />
							{/if}
						</button>
					</div>
				</div>

				<Button
					type="submit"
					disabled={loading}
					class="w-full rounded-full bg-muted text-foreground shadow-none hover:bg-muted/80 cursor-pointer"
				>
					{loading ? 'Signing in...' : 'Sign in'}
				</Button>
			</form>

			<!-- Always-visible Demo Account Details -->
			<div class="rounded-xl border border-border bg-muted/40 p-4 text-sm space-y-2">
				<div class="flex items-center justify-between">
					<span class="font-semibold text-foreground">Demo Account</span>
					<button
						type="button"
						onclick={fillDemoCredentials}
						class="text-xs font-medium text-primary underline hover:opacity-80 cursor-pointer"
					>
						Use demo credentials
					</button>
				</div>
				<div class="space-y-1 text-xs text-muted-foreground">
					<p><span class="font-medium text-foreground">Email:</span> <code>demo@edgevision.local</code></p>
					<p><span class="font-medium text-foreground">Password:</span> <code>DemoUser123!</code></p>
					<p><span class="font-medium text-foreground">Role:</span> Admin (full access)</p>
				</div>
			</div>

			{#if data.allowSignup}
				<p class="text-center text-sm">
					Don't have an account? <a
						href="/signup"
						class="font-medium text-foreground underline hover:text-foreground/80 cursor-pointer">Sign up</a
					>
				</p>
			{/if}
		</div>
	</div>
</div>
