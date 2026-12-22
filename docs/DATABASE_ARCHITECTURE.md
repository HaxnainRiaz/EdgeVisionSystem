# Database Architecture

- **SQLite (`backend/data/locusvision.db`):** Operational state — `users`, `sessions`, `app_settings`, `cameras`, `video_tasks`, `livestream_events`, `alerts`, `camera_health_events`, `pairing_tokens`, `audit_logs`.
- **DuckDB (`backend/data/locus_active.duckdb`):** Analytical telemetry — `zone_events`, `line_events`, `object_tracks`, `queue_samples`, `spatial_heatmap_grid`, `hourly_zone_stats`. Protected by `DuckDBClient.lock` (`threading.RLock`) for concurrent thread safety. All timestamps are stored in naive **UTC**.
- **Parquet (`backend/data/archives/`):** Monthly archival exports of telemetry older than 30 days.

