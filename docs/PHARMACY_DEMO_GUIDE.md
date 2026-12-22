# Pharmacy Demonstration Guide

## Reusable Profile
Edge Vision includes a built-in **Small Pharmacy Monitoring Profile** (`GET /api/reports/pharmacy-profile`) with:
- `entrance_line` (line crossing, `both` directions)
- `counter_queue` (polygon, `role=queue`, 5s sampling, alert when `>= 5` people for `180s`)
- `waiting_bench` (polygon, `role=waiting_bench`, 2s minimum dwell)
- `aisle_1` (polygon, `role=aisle`, 2s minimum dwell)
- `backroom_restricted` (polygon, `role=restricted`, 1s minimum dwell, snapshot alert with 30s cooldown)

## Mock Setup Instructions
1. Use a laptop webcam or paired phone camera overlooking a room with tape marking the entrance, a chair for the waiting bench, a table for the counter, and a marked restricted doorway.
2. Create a camera in **Live Stream**, open **Configure Zones**, and apply the pharmacy zone coordinates.
3. Have consenting volunteers walk across the entrance line, wait at the counter/bench, and step into the restricted zone.
4. Inspect **Live Stream** (real-time SSE events + diagnostics pill) and **Historical Analytics** (hourly footfall, zone dwell, daily report CSV, and alert acknowledgment).

> **Privacy:** Never aim cameras at private consultation areas, readable prescription labels, or medical screens.

