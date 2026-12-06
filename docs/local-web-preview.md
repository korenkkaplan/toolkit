# Local recordings web preview

The Extractor uses the CLI's Android connection monitor. Choose Flight or Device to select the existing grouping routine. The web server binds to 127.0.0.1:8080. The host ADB server handles USB, and the container writes results to the checkout's exports directory.

## Start on macOS

1. Open Docker Desktop 4.34 or later. Enable host networking under Settings → Resources → Network and apply the change.
2. From the toolkit checkout, switch to the preview and start the host ADB server.

```sh
git fetch origin
git switch web/local-recordings
adb start-server
adb devices -l
```

3. Download the preview image and start it.

```sh
docker compose -f compose.web.yaml pull
docker compose -f compose.web.yaml up -d --no-build
```

For a private package, authenticate to ghcr.io with a GitHub account with package read access. To build from your checkout instead, run `docker compose -f compose.web.yaml up -d --build --pull never`.

4. Open http://localhost:8080. Connect an authorized Android device and look for its name and green dot. Disconnect it and check that the name disappears without a page reload.
5. Reconnect the device and run a small export with today's eligible recordings. Test REFF only, then include screen videos. Inspect the exports directory after each run. Flight groups related files by time. Device keeps the output grouped by source.
6. Stop the container with `docker compose -f compose.web.yaml down`. Exported files remain on the host.

## How publishing works

The Dockerfile builds a Linux image containing Python, ADB, the toolkit and the web page. The preview branch's GitHub Actions workflow builds the image, starts it, checks the page and device-state endpoint, then publishes arm64 and amd64 images under the preview tag. Pull the image again and run Compose up after a new publish.

## Preview scope

The browser serves the recording extractor. APK installation and folder reset remain in the CLI. Terminal-only prompts, such as conflicting custom names or clock-correction approval, currently need a CLI session. Sampled device state is refreshed every 1.5 seconds. The device monitor can show Android models that the extractor does not support.
