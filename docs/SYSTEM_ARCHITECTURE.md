# System Architecture

```text
Camera (USB / RTSP / MP4) or Mobile Browser (WebRTC via aiortc)
                         │
                         ▼
      StreamContext Capture Thread (or push_external_frame)
      Resizes once to preset max_width (e.g. 640px)
      Lightweight CameraHealthMonitor (64x48 stats)
                         │
                         ▼
         1-Slot Latest-Frame Buffer (drops stale frames)
               ┌─────────┴─────────┐
               ▼                   ▼
   Preview Thread              Inference Thread
   (only if viewers > 0)       (rate-limited 4–8 FPS)
   Shared JPEG encode (q=65)   YOLO11n ONNX + ByteTrack
   Bounded queue=2/client      Bottom-center Lines & Zones
               │               Queue & Restricted Alerts
               ▼                   │
      MJPEG /video stream          ▼
                         SQLite (alerts, events, cameras)
                         DuckDB (zone_events, line_events,
                                 object_tracks, queue_samples)
                                   │
                                   ▼
                 Dashboard, Stream Analysis, Daily Reports
```

