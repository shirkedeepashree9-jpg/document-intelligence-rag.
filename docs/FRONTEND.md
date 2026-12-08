# Nova DocIntel frontend

The React and TypeScript application uses a Tailwind design system and the versioned Nova API. It provides Knowledge Assistant, Document Management, Evaluation Dashboard, and System Monitoring views. Nova Manufacturing and all operational examples are fictional.

## Start the workspace

Prepare the local backend and issue a token with the [REST API guide](REST_API.md). From the repository root, use Node.js 24 and run:

```sh
node frontend/scripts/setup.mjs
node frontend/scripts/build.mjs --dev
```

Open `http://127.0.0.1:5173`. Vite proxies `/api/v1` to `http://127.0.0.1:8000`. Set `NOVA_WEB_API_URL` to override that destination for development or preview. A separate static deployment should proxy `/api/v1` on the same origin. On a fresh checkout the setup script fetches the integrity-checked locked React and Vite packages and the pinned standalone Tailwind CLI. It invokes no package manager. On macOS or Linux it requires curl and tar. Set `NOVA_TAILWIND` to a standalone version 3.4.17 executable if you manage it separately.

Select **Sign in** and paste the short-lived token issued by the server operator. The backend verifies the role. The app keeps the token in memory and requests it again after a reload. Evaluation is available to admin and engineer roles. Document uploads and deletions require admin. The server independently authorizes retrieval and PDF downloads.

The assistant displays streaming progress and uses only the validated final SSE answer for text and citations. PDFs open at the cited page when the browser's native viewer supports inline PDFs. The preview always includes authorized excerpts and a download control. Admins can track recent jobs from their current browser session. Only job IDs are saved in session storage. Job state itself is persisted by the API.

Evaluation renders real measured summaries served by the backend, including the selected split and category, scored denominators, and recorded failure reasons. Monitoring reads dependency readiness and process-local HTTP and generation telemetry. Probe traffic is excluded from request counts, and metrics reset when the API process restarts.

## Build and test

```sh
node frontend/scripts/setup.mjs --test-tools
node frontend/scripts/build.mjs
node --experimental-transform-types --disable-warning=ExperimentalWarning --test frontend/tests/api.test.mjs
node --test frontend/tests/browser.test.mjs
```

The build writes `frontend/dist/`. Browser tests default to Google Chrome at the standard macOS location. Set `NOVA_BROWSER` to the Chrome or Chromium executable on other installations. The tests use browser-isolated API fixtures to exercise sign-in, permissions, streaming, uploads, delete confirmation, benchmark and monitoring states. Axe runs WCAG A and AA checks on selected desktop and mobile states.

## Original visual asset

The built-in image generation tool created [the workshop photograph](../frontend/public/industrial-cell.jpg) for this fictional workspace. The image was resized and compressed for the assistant banner.

> Use case: product-mockup, asset type: decorative photo in the right half of a compact enterprise dashboard welcome banner. Create a cinematic photorealistic wide 3:2 factory automation scene for fictional Nova Manufacturing, no markings or logos. A refined steel articulated industrial robotic arm and tooling with braided dark cables, shot while stationary from a low oblique angle inside an orderly factory cell. Put the recognizable robot assembly on the right half and center-right, with left third fading into unlit deep petroleum navy. Moody navy shadows, muted steel highlights and a few restrained teal indicator lights, photographic detail, understated high-end editorial art direction. No humans, no branding, no letters, no watermark, no graphic overlays. Render dark enough to blend into solid #102339 on the left.
