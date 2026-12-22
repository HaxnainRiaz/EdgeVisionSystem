# Wireless Mobile Camera Setup (QR + WebRTC)

## Overview
Edge Vision lets any Android or iPhone browser act as a live monitoring camera over local Wi-Fi with **no mobile app installation**.

## Steps to Pair a Phone
1. Start Edge Vision using `start-local.bat`.
2. Open the dashboard (`http://localhost:5173`) and go to **Wireless Camera** (`/pairing`) in the sidebar.
3. Enter a camera name (e.g., `Entrance Phone`) and verify the **Laptop LAN IP** (never `127.0.0.1` or `localhost`).
4. Click **Generate QR Code**.
5. Scan the QR code with your phone's camera app to open `http(s)://<LAN_IP>:5173/mobile-camera/<token>`.
6. Tap **Start Camera (Video Only)** and grant camera permission (microphone is never requested).
7. The phone streams via WebRTC (`aiortc`) directly into Edge Vision's AI pipeline.

## Local HTTPS Note (Mobile Browsers)
Modern mobile browsers (`Safari` on iOS, `Chrome` on Android) require a **secure context (HTTPS)** to access `navigator.mediaDevices.getUserMedia` on non-localhost LAN IPs.
- For local LAN testing with a phone, serve the frontend/backend over trusted local HTTPS (e.g., using `mkcert` certificates for your LAN IP) and enable **"Use HTTPS URL"** when generating the QR code.
- **Limitations:** Mobile browsers pause WebRTC video if the app is backgrounded or the screen locks. Keep the browser tab in the foreground and screen awake during monitoring.

