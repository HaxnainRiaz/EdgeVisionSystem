<script lang="ts">
	import * as Sidebar from '$lib/components/ui/sidebar/index.js';
	import { Home, Radio, ScanSearch, Settings, Activity, Server, Smartphone, ReceiptText } from '@lucide/svelte';
	import Echo from '$lib/components/svg/echo.svelte';
</script>

<Sidebar.Root collapsible="icon">
	<Sidebar.Header>
		<Sidebar.Menu>
			<Sidebar.MenuItem>
				<Sidebar.MenuButton class="pointer-events-none data-[slot=sidebar-menu-button]:!p-1">
					<Echo class="!size-6" />
					<span class="text-base font-semibold group-data-[collapsible=icon]:hidden"
						>Edge Vision</span
					>
				</Sidebar.MenuButton>
			</Sidebar.MenuItem>
		</Sidebar.Menu>
	</Sidebar.Header>
	<Sidebar.Content>
		<Sidebar.Group>
			<Sidebar.Menu>
				<Sidebar.MenuItem>
					<Sidebar.MenuButton>
						{#snippet child({ props })}
							<a href="/" {...props}>
								<Home />
								<span>Home</span>
							</a>
						{/snippet}
					</Sidebar.MenuButton>
				</Sidebar.MenuItem>
			</Sidebar.Menu>
		</Sidebar.Group>
		<Sidebar.Group>
			<Sidebar.GroupLabel>Monitor</Sidebar.GroupLabel>
			<Sidebar.Menu>
				<Sidebar.MenuItem>
					<Sidebar.MenuButton tooltipContent="Live Stream">
						{#snippet child({ props })}
							<a href="/livestream" {...props}>
								<Radio />
								<span>Live Stream</span>
							</a>
						{/snippet}
					</Sidebar.MenuButton>
				</Sidebar.MenuItem>
				<Sidebar.MenuItem>
					<Sidebar.MenuButton tooltipContent="Wireless Mobile Camera">
						{#snippet child({ props })}
							<a href="/pairing" {...props}>
								<Smartphone />
								<span>Wireless Camera</span>
							</a>
						{/snippet}
					</Sidebar.MenuButton>
				</Sidebar.MenuItem>
				<Sidebar.MenuItem>
					<Sidebar.MenuButton tooltipContent="Historical Analytics">
						{#snippet child({ props })}
							<a href="/analytics" {...props}>
								<Activity />
								<span>Historical Analytics</span>
							</a>
						{/snippet}
					</Sidebar.MenuButton>
				</Sidebar.MenuItem>
				<Sidebar.MenuItem>
					<Sidebar.MenuButton tooltipContent="POS & Event Intelligence">
						{#snippet child({ props })}
							<a href="/pos" {...props}>
								<ReceiptText />
								<span>POS &amp; Events</span>
							</a>
						{/snippet}
					</Sidebar.MenuButton>
				</Sidebar.MenuItem>
			</Sidebar.Menu>
		</Sidebar.Group>
		<Sidebar.Group>
			<Sidebar.GroupLabel>Analyze</Sidebar.GroupLabel>
			<Sidebar.Menu>
				<Sidebar.MenuItem>
					<Sidebar.MenuButton tooltipContent="Video Analytics">
						{#snippet child({ props })}
							<a href="/video-analytics" {...props}>
								<ScanSearch />
								<span>Video Analytics</span>
							</a>
						{/snippet}
					</Sidebar.MenuButton>
				</Sidebar.MenuItem>
			</Sidebar.Menu>
		</Sidebar.Group>
		<Sidebar.Group>
			<Sidebar.GroupLabel>System</Sidebar.GroupLabel>
			<Sidebar.Menu>
				<Sidebar.MenuItem>
					<Sidebar.MenuButton tooltipContent="System Status">
						{#snippet child({ props })}
							<a href="/system" {...props}>
								<Server />
								<span>System</span>
							</a>
						{/snippet}
					</Sidebar.MenuButton>
				</Sidebar.MenuItem>
			</Sidebar.Menu>
		</Sidebar.Group>
	</Sidebar.Content>

	<Sidebar.Footer>
		<Sidebar.Menu>
			<Sidebar.MenuItem>
				<Sidebar.MenuButton>
					{#snippet child({ props })}
						<a href="/settings" {...props}>
							<Settings />
							<span>Settings</span>
						</a>
					{/snippet}
				</Sidebar.MenuButton>
			</Sidebar.MenuItem>
		</Sidebar.Menu>
	</Sidebar.Footer>
	<Sidebar.Rail />
</Sidebar.Root>
