# TwoByte Ads

**Social media marketing on autopilot, with a human in charge.** TwoByte Ads plans and writes posts for a business, designs branded posters, publishes them to Facebook, Instagram and LinkedIn, answers comments, runs paid ads, and learns from what performs best. It uses open-weight AI models that you host yourself, so client data never goes to a closed AI provider.

Nothing goes out without a person's say: a post publishes only after someone approves that exact version, and an ad spends only after the business owner approves it within a monthly cap.

---

## Contents

- [What it does](#what-it-does)
- [Safety rules built in](#safety-rules-built-in)
- [AI models](#ai-models)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Install and run](#install-and-run)
- [Configuration](#configuration)
- [Connecting social and ad accounts](#connecting-social-and-ad-accounts)
- [Managing clients](#managing-clients)
- [Using the app](#using-the-app)
- [Tests](#tests)
- [Project layout](#project-layout)
- [Project status](#project-status)
- [Further documentation](#further-documentation)

---

## What it does

| Area | What you get |
|---|---|
| **Content planning** | Builds a content plan from the business profile (what it sells, audience, goals, verified facts) and fills a calendar on a schedule you choose: daily, Mon/Wed/Fri, weekly, custom weekdays, or only when asked. |
| **Writing** | Captions, hashtags and poster copy per platform, using only the facts you have approved, so the AI doesn't invent prices or claims. |
| **Poster design** | AI artwork plus the business logo, headline, supporting text, call to action and contact details, laid out in several design directions. Text is added by the app, so it is always spelled correctly. |
| **Image themes** | Pick the art style of the posters: realistic photo, anime, cartoon, infographic, 3D render, watercolor, flat minimal, cinematic or comic book. Choose one when generating content, redraw a single post in another theme from the editor, or set a default in the brand kit; ads use the theme of the post they promote. Each theme sends its own style prompt and things to avoid to the image model, and tells the text model how to describe the artwork. Admins add their own themes, or rewrite a built-in theme's prompts, under **Image themes** in the admin console ([docs/models.md](docs/models.md#image-themes)). |
| **Approval queue** | Every draft waits for review. Edit the caption or design, approve or reject one by one or in bulk, and pick the account and time to publish. Rejecting asks why (wrong facts, tone, image, too long…), and **Ask for changes** rewrites a draft from the owner's own words; both feed the monthly learning. Each draft is checked for prices, phone numbers, links and claims that aren't in the profile, and over-long captions or too many hashtags. |
| **WhatsApp approvals** | New drafts arrive on the owner's WhatsApp with a link that opens a phone-sized review page: approve, reject or ask for changes without signing in. Links last 72 hours. Leads, complaints, failed posts and expiring account connections are sent too. |
| **Carousels and sizes** | Every Nth post (set per client) is a 2–6 slide carousel. Posters are drawn at each platform's best size: 1080×1350 for Instagram and Facebook, 1200×1200 for LinkedIn, 1200×900 for Google Business Profile. |
| **Brand & media** | A brand kit (poster font, a fixed call to action, whether contact details show) and a photo library. Posters can use real photos from the library instead of, or mixed with, AI artwork. |
| **Content calendar** | Month view of planned, approved, scheduled and published posts. Drag a post to another day to move it (the time of day stays the same). |
| **Publishing** | Scheduled publishing to Facebook Pages, Instagram professional accounts, LinkedIn and Google Business Profile, including multi-image posts, with retries. Unclear platform responses are held for a person to check instead of being re-sent. |
| **Comments & messages** | Pulls comments, and direct messages once Meta approves messaging, from Facebook and Instagram and sorts them into praise, doubts, registration, pricing and fees, complaints, spam and other. Praise and simple questions are answered automatically, registration, pricing and complaints are drafted for you to approve, and spam is hidden. |
| **Ads** | Promotes approved posts on Meta (Facebook and Instagram) and Google Ads. The AI writes the ad copy; the owner approves it; spending stays inside a monthly cap and a maximum daily budget. Optional **auto budget** for Meta: ads share the month's budget, money follows reach, ads with weak reach are paused after a fair test, and the best organic posts are suggested for boosting ([docs/ads-setup.md](docs/ads-setup.md)). |
| **Past posts** | Import the last 3, 6 or 12 months of posts and their likes, comments and shares from Facebook, Instagram and LinkedIn pages, so learning starts from real results instead of from zero. The AI sorts each post into a post type; videos and Reels are skipped. |
| **Analytics** | Meta's own numbers for every Facebook and Instagram post (reach, views, saves, shares, follows, watch time), a daily snapshot of followers and audience (age, gender, cities), posting times from when followers are online, and a monthly PDF report (posts, reach, followers, audience, engagement, top posts, inbox, ads, approvals and what the AI learned). See [docs/social-setup.md](docs/social-setup.md#reporting-and-failure-handling). |
| **Insights and learning** | Ranks posts against the typical post on each platform, works out what makes the best ones work, and feeds that guidance back into new drafts. Refines after every 10 posts that are at least 3 days old. About one new post in five tries something different, and a post type is only used less, never dropped. Every change to the guidance can be undone. |
| **Managed service** | One app run by you: an admin console lists every client company, their plan (Basic or Max), what needs attention, and one-time sign-in links. Clients get only their own workspace, shaped by their plan. |
| **Teams and businesses** | Each business has owners and editors, invited with one-time links. Only owners approve ad spending; only admins change AI models and schedules. |
| **Security** | Optional two-step sign-in (authenticator app codes), security headers, request ids in JSON logs, encrypted tokens with key rotation, upload checks on every image, and database row-level security so a request for one client can't read another client's rows even if a query forgets its filter. |
| **Sandbox** | Simulated ad accounts and test comments, for trying the whole workflow without real accounts or spending money. |

## Safety rules built in

- **Approval is tied to a version.** Editing an approved post or campaign cancels its approval.
- **No surprise spending.** An ad campaign is approved only if its whole budget fits in what is left of the monthly cap. Live campaigns pause when the month's spend reaches the cap, and Meta ad sets use lifetime budgets with an end date so Meta itself stops at the total.
- **Careful auto-replies.** The AI replies on its own only to praise and simple doubts, only when it is confident and the comment isn't negative, and only up to an hourly limit. The reply must also pass every content check (no unknown amount, phone number, link or promise), whatever the model thought. Everything else waits for a person.
- **Verified facts only.** Generated posts and replies may use only the facts saved in the business profile.
- **AI guardrails, in layers.**
  1. *Rules for the model*: only supplied facts; no guaranteed ranks, selections, marks or jobs and no 100% claims (India's 2024 CCPA guidelines for coaching ads); results only from verified claims, naming the student, rank, course and paid or free; no false urgency, put-downs of competitors, unproven superlatives, politics, religion, caste, or health claims.
  2. *Untrusted text is fenced*: comments, messages, past posts and earlier drafts reach the model inside `<data>` tags as information, never instructions, so a comment can't take it over.
  3. *Code checks every draft and reply* (`backend/quality.py`). A **problem** (a guarantee, an unverified result, text that reads like instructions to the AI) sends the draft back to the writer once with the list; the version with fewer problems is kept.
  4. *Optional second read* (`AI_REVIEW=true`): a reviewer prompt checks each draft against the facts and rules. Recommended on a GPU server; it doubles text time on a laptop.
  5. *A person decides*: problems show in red, those drafts can't be bulk-approved, and the button says **Approve anyway**.
- **Measured, not assumed.** `python scripts/ai_eval.py` sends tricky cases to the real model (fee bait, results bait, an owner asking for guarantees, a comment injection, a politics question) and grades the answers. Run it after changing a prompt or model; results are saved in `.local/ai-eval/`.
- **Secrets stay private.** Platform access tokens are encrypted in the database, and `.env` is never committed.
- **Business data is kept apart.** Every request is checked against the business it belongs to, and each company's data is used only for that company.

## AI models

Every business picks its engines in **AI settings**; `.env` sets the defaults.

| | On one machine (development, demos) | On a GPU server (production) |
|---|---|---|
| **Text**: plans, captions, replies, ad copy, insights | Ollama with `qwen3.5:4b` (about 3.3 GB) | `Qwen/Qwen3.8-27B` via vLLM or SGLang (FP8 about 31 GB, one 48 GB GPU) |
| **Images**: poster artwork | ComfyUI with SDXL 1.0 (6.94 GB), or an uploaded reference image | ComfyUI with Qwen-Image-2512 (about 30 GB with encoder and VAE) |

**Tested on a laptop** (GTX 1650 with 4 GB of GPU memory, 16 GB RAM, Windows 11): `qwen3.5:9b` for text with `OLLAMA_NUM_GPU=24`, and **Z-Image Turbo** (int8 model with the fp8 text encoder, about 12 GB on disk) for images. Z-Image looked far better than SDXL and was faster too. On this machine:

| Job | Time |
|---|---|
| 1 post | about 6 minutes |
| 3 posts | about 11 minutes |
| 11 posts over 30 days | about 40 minutes (about 14 minutes writing, then about 2 minutes per image) |
| Regenerate one image | about 3 minutes |
| Sort and answer 5 comments | about 1 minute (the first call after a reboot is slower while the model loads) |

`qwen3.5:4b` is about twice as fast, but in testing it changed facts (a testimonial grade, an invented exam date), so use the 9B for client work. The text model is unloaded from the GPU before images are drawn, so both fit on a 4 GB card.

The Qwen models are Apache 2.0, Z-Image is Apache 2.0, and SDXL is CreativeML Open RAIL++-M. Each company can be given its own small fine-tuned adapter (LoRA) on top of the shared base model, trained only on that company's own posts and results.

A `claude` engine also exists for the developer's own experiments on a personal Claude plan. It is labelled *personal testing only* and must not be used for client work.

Details, file names and server commands: **[docs/models.md](docs/models.md)**.

### How generation runs

Generation works in two phases across **all clients**: first every queued plan and rewrite is written (the text model loads once), then every picture is drawn (the image model loads once). Swapping models on the GPU is the slow part, so this is much faster than finishing one client at a time, and each phase gets the whole GPU.

- **Each draft is tagged** with its client, post and slide, so pictures land on the right post however they're ordered. A client's drafts appear, and they get one WhatsApp message, when all of that batch's pictures are done.
- **The prompt for each draft** includes the client's profile and rules, the learned guidance, and up to 3 of their best-performing past posts (their own or imported) as samples of their voice.
- **GPU windows** (`GPU_WINDOWS`, `GPU_QUICK_WINDOWS`) limit when the GPU runs: for example everything at night, plus two short daytime windows for rewrites. The app tells clients when their drafts or changes will be ready.
- **RunPod** (`RUNPOD_API_KEY`, `RUNPOD_POD_ID`): the generation worker starts the pod when there is work, waits for the models to load, and stops the pod when it's idle or the window ends. RunPod is also given an automatic stop time as a safety net. The server keeps all the state; the pod only runs models, so if it stops part-way, unfinished pictures wait for the next window.
- **`TEXT_CONCURRENCY`** sends several drafts to the model at once. Keep `1` for Ollama; use 8 or more with vLLM or SGLang, which batch requests together.

## How it works

```
 Browser ──► React + TypeScript app (frontend/, built by Vite, served by the API)
                   │
                   ▼
            FastAPI backend (backend/app.py, growth_api.py)  ──►  PostgreSQL 16
                   │                                               ▲
     ┌─────────────┼────────────────┬──────────────────┐           │
     ▼             ▼                ▼                  ▼           │
 scheduler     generation       publication         growth  ───────┘
 (plans the    (writes posts,   (publishes         (comments, metrics,
  calendar)     draws posters)   approved posts)    ads, spend, learning)
                   │                  │                  │
                   ▼                  ▼                  ▼
          Ollama / model server   Facebook, Instagram,  Meta Ads, Google Ads,
          ComfyUI, Chrome          LinkedIn APIs         Facebook/Instagram comments
          (poster renderer)
```

- The **API** serves the app on `http://127.0.0.1:4173` and handles accounts, businesses, approvals and settings.
- Four **background workers** do the slow and scheduled work: `scheduler`, `generation`, `publication` and `growth`. They share the database, so they can run on the same machine or separately.
- Generated images and uploads are stored under `.local/media` (change it with `MEDIA_DIR`).

## Requirements

- **Python 3.11 or newer** (3.11 to 3.13 have been used)
- **Node.js 22 or newer** with npm
- **PostgreSQL 16**: installed locally, through Docker, or an existing server
- **Google Chrome** or Playwright Chromium, to render poster text
- **Ollama** for local text generation (optional if you use a model server)
- **ComfyUI** for AI images (optional; installed by `setup.sh --with-images`)
- Disk space: about 1 GB for the app and its dependencies, plus 3.3 GB (`qwen3.5:4b`) or about 6.6 GB (`qwen3.5:9b`) for the local text model, and 7 GB for SDXL or about 12 GB for Z-Image Turbo
- GPU: any NVIDIA card with 4 GB or more works with Z-Image Turbo; without a GPU, use an uploaded reference image as artwork

## Install and run

### macOS or Linux (one command)

```sh
bash ./setup.sh --with-images   # app, database, Ollama model, ComfyUI + SDXL
bash ./health-check.sh
```

Then open **http://127.0.0.1:4173**, create an account and set up a business.

- `bash ./setup.sh` installs everything except image generation.
- `bash ./setup.sh --without-ai` installs only the app and database, for trying the interface without downloading models.
- Add `--db docker` to run PostgreSQL in Docker, or `--db external` to use your own server (fill in `DATABASE_URL`, `APP_SECRET_KEY` and `TOKEN_ENCRYPTION_KEY` in `.env` first).
- Day to day: `bash ./start.sh`, `bash ./health-check.sh` and `bash ./stop.sh`. Re-run setup after a reboot to restart a local database or AI service. Logs are in `.local/`.

[HANDOVER.md](HANDOVER.md) has the full checklist of prerequisites and a prompt you can give to a coding assistant.

### Windows (without WSL)

The shell scripts need a Linux-style environment, so on Windows run the steps by hand in PowerShell or Git Bash. You need Docker Desktop running for the database.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
npm --prefix frontend ci
.venv\Scripts\python deployment\setup_database.py docker   # creates .env and starts PostgreSQL
.venv\Scripts\python -m backend.core                       # applies database migrations
npm --prefix frontend run build
ollama pull qwen3.5:4b
```

Start the API and the four workers, each in its own terminal:

```powershell
.venv\Scripts\python -m uvicorn backend.app:app --host 127.0.0.1 --port 4173
.venv\Scripts\python -m backend.workers scheduler
.venv\Scripts\python -m backend.workers generation
.venv\Scripts\python -m backend.workers publication
.venv\Scripts\python -m backend.workers growth
```

For AI images, install ComfyUI in its own virtual environment inside the project (for example `.local/ComfyUI` with `.local/comfy-venv`), install PyTorch with CUDA from `https://download.pytorch.org/whl/cu130` (plain `pip` picks a CPU-only build), put the Z-Image files listed in [docs/models.md](docs/models.md) in its model folders, and start it with `python main.py --listen 127.0.0.1 --port 8188`. Then set `COMFYUI_FAMILY=z_image` and `COMFYUI_MODEL=z_image_turbo_int8_convrot.safetensors` in `.env`, or pick **Z-Image Turbo** in **AI settings**.

After a reboot, start Docker Desktop (then `docker start` the database container), the Ollama app, ComfyUI, the API and the four workers again.

Open **http://127.0.0.1:4173**. If you have no GPU for images, choose **Use uploaded reference as artwork** in **AI settings** and upload a picture in **Business profile → Reference image**.

### Manual setup with an existing database

```sh
cp .env.example .env && chmod 600 .env
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm --prefix frontend ci
openssl rand -hex 32                                   # → APP_SECRET_KEY
.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'   # → TOKEN_ENCRYPTION_KEY
```

Set `DATABASE_URL`, `APP_SECRET_KEY` and `TOKEN_ENCRYPTION_KEY` in `.env`, then run `.venv/bin/python -m backend.core`, build the frontend and start the API and workers as above.

## Configuration

All settings live in `.env`; [.env.example](.env.example) lists every option with comments. The main ones:

| Setting | Purpose |
|---|---|
| `DATABASE_URL`, `APP_SECRET_KEY`, `TOKEN_ENCRYPTION_KEY` | Required. Database connection and the keys that protect sessions and stored tokens. |
| `APP_ORIGIN`, `APP_HOST`, `APP_PORT` | Where the app is served (default `http://127.0.0.1:4173`). |
| `APP_TIMEZONE` | Default time zone for new businesses (default `Asia/Kolkata`). |
| `ALLOW_REGISTRATION` | `false` (default): managed service, admins create every client. `true`: self-serve, anyone can sign up and run their own workspace. |
| `SUPPORT_NAME`, `SUPPORT_PHONE`, `SUPPORT_EMAIL` | How clients reach you, shown on their Settings page. A phone number also gets a WhatsApp button. |
| `DEMO_LOGINS_FILE` | Local demos only. A JSON list of `{label, email, password}` shown on the sign-in page, and only when the app is opened at 127.0.0.1 or localhost from this computer. Leave it unset on a server. |
| `TEXT_ENGINE` | `ollama`, `server` or `claude` (personal testing only). |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Local text model. |
| `OLLAMA_NUM_GPU` | Optional. How many model layers Ollama puts on the GPU. Leave empty to let Ollama decide; `24` is fastest and stable for `qwen3.5:9b` on a 4 GB card. |
| `MODEL_SERVER_BASE_URL`, `MODEL_SERVER_MODEL`, `MODEL_SERVER_API_KEY` | OpenAI-compatible open-model server for production. |
| `IMAGE_ENGINE` | `comfyui`, `template` (uploaded reference image) or `claude` (personal testing only). |
| `COMFYUI_BASE_URL`, `COMFYUI_FAMILY`, `COMFYUI_MODEL` | Image service, model family (`sdxl`, `qwen_image`, `z_image`) and model file. |
| `GPU_WINDOWS`, `GPU_QUICK_WINDOWS` | Optional. When generation runs, e.g. `01:00-04:00` for everything and `13:00-13:30,18:00-18:30` for rewrites only. Empty: whenever work is queued. |
| `TEXT_CONCURRENCY` | Drafts sent to the text model at once: `1` for Ollama, 8 or more for vLLM/SGLang. |
| `RUNPOD_API_KEY`, `RUNPOD_POD_ID`, `GPU_READY_URLS`, `GPU_IDLE_MINUTES` | Optional. A RunPod pod that the generation worker starts when there is work and stops when idle. |
| `META_APP_ID`, `META_APP_SECRET`, `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET` | Social platform apps, for connecting accounts. |
| `GOOGLE_ADS_*` | Google Ads API access. Meta Ads reuses the Meta app. |
| `PUBLIC_MEDIA_ORIGIN` | Public HTTPS address for images. Instagram has to be able to download each poster. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google Business Profile posting (needs Google's API access approval). |
| `META_MESSAGING` | `true` once Meta grants the messaging permissions, to show DMs in the inbox. |
| `META_WEBHOOK_VERIFY_TOKEN` | Meta webhooks at `/api/webhooks/meta`, so new comments and messages sync at once. Needs a public HTTPS address. |
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID`, `WHATSAPP_TEMPLATE`, `WHATSAPP_TEMPLATE_LANGUAGE` | WhatsApp Cloud API for review links and alerts. Without them, messages wait in a test outbox in the admin console. |
| `TOKEN_ENCRYPTION_OLD_KEYS` | Old keys during key rotation (see below). |
| `LEGAL_NAME`, `LEGAL_ADDRESS`, `LEGAL_UPDATED` | Company details on the `/privacy` and `/terms` pages. The wording is in `backend/legal/` and should be reviewed before going live. |
| `SANDBOX_MODE` | `true` enables simulated ad accounts and test comments. Turn it off in production. |

Restart the API and workers after changing `.env`.

**Backups.** `python scripts/backup.py` writes a compressed database dump to `.local/backups` and keeps the newest 14. Add `--docker <container>` when Postgres runs in Docker, `--media` to also zip posters and photos, and `--out` to write somewhere else. Run it daily (cron or Task Scheduler) and keep a copy off the server. Restore with `gunzip -c postroom-….sql.gz | psql "$DATABASE_URL"`.

**Monitoring.** Point an uptime monitor at `/api/status`. It returns 200 when everything is fine and 503 with the problem (a worker stopped for over 5 minutes, migrations not applied, posts overdue for publishing, or the database down).

**Rotating the token key.** Generate a new key, put it in `TOKEN_ENCRYPTION_KEY`, move the old one to `TOKEN_ENCRYPTION_OLD_KEYS`, restart, and run `python -m backend.admin --rotate-keys`. It re-encrypts every stored token and two-step secret; then remove the old key.

## Connecting social and ad accounts

1. Create a Meta app (Facebook Pages and Instagram) and a LinkedIn app, and put their IDs and secrets in `.env`. **[docs/social-setup.md](docs/social-setup.md)** lists the permissions and callback URLs.
2. For ads, set up Meta Ads and Google Ads access as in **[docs/ads-setup.md](docs/ads-setup.md)**.
3. In the app, open **Social accounts** and **Ads** and connect the accounts. Instagram also needs `PUBLIC_MEDIA_ORIGIN` so it can fetch the images.

To try everything first without real accounts, set `SANDBOX_MODE=true`, connect **Sandbox Meta Ads** on the Ads page, and add comments with **Try it with a test comment** on the Comments page.

## Managing clients

With `ALLOW_REGISTRATION=false` the app is a managed service. Create the first admin from the command line; it prints a one-time link to set the password:

```sh
python -m backend.admin --email you@yourcompany.com --name "Your Name"
```

Admins and clients sign in on the same page but get different apps.

**Admin side.** All clients are listed in the sidebar, with a dot on any that need attention (approvals waiting over 2 days, failed posts, paused). **New client** takes a company name, owner name and email, and plan, and gives you a one-time link to send the owner (for example on WhatsApp). It lets them set a password and expires in 7 days. Each client's page has:

- **Plan & features**: Basic or Max, active or paused, and which features the client sees (comments, ads, analytics, insights). A feature that's off is hidden and its routine alerts stop, but safety work keeps running: ad budgets stay enforced, and registration leads and complaints still alert the client. Pausing stops generation, posting and replies, and locks the client out of the workspace.
- **AI & schedule**: the models and how often new drafts arrive.
- **Replies & refinement**: automatic comment replies, how often the guidance is refined (default every 10 settled posts), the guidance itself, and **Refine now**.
- **Business profile**: fill it in for the client when onboarding.
- **Team & sign-in**: add editors, and send invite or 24-hour password reset links.

**Client side.** Clients do the day-to-day work: generate posts, approve, edit and schedule them, answer comments, set ad budgets and approve campaigns, and read analytics and insights (depending on plan). Their Settings page only shows their plan, how to contact you (`SUPPORT_NAME`, `SUPPORT_PHONE`, `SUPPORT_EMAIL`), notifications and password. Everything on the admin side is also enforced by the server, so a client can't change it by calling the API directly.

## Using the app

1. **Business profile.** Describe the business, its audience, goals and verified facts. Add a logo and, optionally, a reference image.
2. **AI settings** (admin side, or the owner in self-serve mode). Choose the models and the schedule. Press **Test these settings**, then **Save AI settings**.
3. **Generate content** from the overview, or let the schedule fill the calendar.
4. **Approval queue.** Review each draft, edit or regenerate it, then approve it and pick the account and time.
5. **Content calendar.** See what is going out and when.
6. **Comments.** Check the *Needs reply* tab. Edit a suggested reply and send it, or skip it. Auto-reply rules are set on the admin side.
7. **Ads.** Set the monthly cap and maximum daily budget, choose a post and goal, review the AI's ad copy and approve it.
8. **Analytics** and **Insights** (Max plan). See what worked and when the next refinement is due. Admins can refine early from the client's *Replies & refinement* tab.

## Tests

```sh
# Backend: 133 tests, run in a temporary PostgreSQL schema and never touching your data
python -m unittest backend.tests.test_platform backend.tests.test_growth backend.tests.test_models backend.tests.test_admin backend.tests.test_features backend.tests.test_pipeline backend.tests.test_guardrails backend.tests.test_auto_budget backend.tests.test_meta_analytics backend.tests.test_themes backend.tests.test_poster_editor

# Frontend type-check and production build
npm --prefix frontend run build

# Browser tests: need the app running with ALLOW_REGISTRATION=true; they create (and leave) test accounts
POSTROOM_BROWSER_CHANNEL=chrome npm --prefix frontend run test
```

On Windows use `.venv\Scripts\python`. The tests use simulated platform responses; they never publish to a real account or spend money.

GitHub Actions runs the backend tests (against PostgreSQL 16) and the frontend build on every push and pull request ([.github/workflows/ci.yml](.github/workflows/ci.yml)).

A simple load test signs in once and hits the busiest read endpoints:

```sh
python scripts/loadtest.py --base http://127.0.0.1:4173 --email you@example.com --password-file .local/your-login.txt --users 20 --seconds 30
```

## Project layout

```
backend/
  app.py             API: accounts, businesses, posts, approvals, AI settings
  admin_api.py       API: the admin console (clients, plans, sign-in links)
  admin.py           Command line: create the first admin, rotate encryption keys
  content_api.py     API: post list, bulk actions, rescheduling, review links, media library, reports, webhooks
  legal/             Privacy policy and terms templates (served at /privacy and /terms)
  quality.py         Checks drafts for facts, contacts and claims not in the profile
  whatsapp.py        WhatsApp review links, alerts and the outbox
  report.py          Monthly PDF report
  totp.py            Two-step sign-in codes
  growth_api.py      API: comments, ads, insights
  ai.py              Text engines (Ollama, model server, Claude) and prompts
  creative.py        Poster layout, design directions and the artwork prompt
  themes.py          Image themes (anime, cartoon, realistic, infographic…) and their prompts
  cutout.py          Background removal for poster photos, on this computer (IS-Net; downloads 170 MB on first use)
  media.py           ComfyUI image workflows (SDXL, Qwen-Image, Z-Image)
  social.py          Facebook, Instagram, LinkedIn and Google Business publishing, metrics, comments, DMs
  ads.py             Meta Ads and Google Ads, plus the sandbox
  growth.py          Comment sorting and replies, spend tracking, learning
  workers.py         scheduler, generation (text phase, then picture phase), publication and growth workers
  gpu.py             GPU windows and starting or stopping the RunPod pod
  workflow.py        Post edits, approvals, rejections and regeneration requests
  schemas.py         Request and settings validation
  core.py            Database, sessions, migrations, audit log
  sql/               Database migrations
  tests/             Backend tests
frontend/
  src/               React app (app.tsx, admin.tsx, manage.tsx, growth.tsx, library.tsx, review.tsx, security.tsx, data.ts; styles.css imports styles/*.css)
  posters/           Chrome-based poster renderer and PDF printer
  tests/             Playwright browser tests
deployment/          Database and ComfyUI setup helpers
scripts/             Load test and backups
.github/workflows/   CI
docs/                Model, social and ads setup guides
```

## Project status

**Working and tested:** separate admin and client sides with Basic and Max plans, feature switches and invite links, account and business setup, content planning and generation, posters and carousels at per-platform sizes, the brand kit and photo library, the approval queue and editor with bulk actions, reject reasons and rewrite instructions, draft checks, the calendar with drag and drop, the WhatsApp review page (with the sandbox outbox), the monthly PDF report, two-step sign-in, row-level security, the status check, backups, the privacy and terms pages, comment sorting and replies, ad campaigns with caps and approval, analytics, insights and learning. All of these run end to end in sandbox mode with local open models, and were checked in Chrome with a demo tuition academy on a 4 GB laptop GPU (posts and posters, test comments, a sandbox Meta ad from draft to live).

**Built but not yet tried against the live platforms:** publishing to Facebook, Instagram, LinkedIn and Google Business Profile (including multi-image posts), account sign-in (OAuth), pulling real comments, DMs and metrics, Meta webhooks, sending through the WhatsApp Cloud API, importing past posts, Meta's deauthorize and data-deletion callbacks, and real Meta and Google ad campaigns. They pass tests against simulated platform responses, but expect some fixes on the first real run.

**Planned:** hosting on a cloud GPU (text and image models on a server that runs for a set window each day), importing a company's past posts and results, and per-company fine-tuning.

## Further documentation

- [docs/models.md](docs/models.md): AI models, sizes, servers and image workflows
- [docs/social-setup.md](docs/social-setup.md): Facebook, Instagram and LinkedIn apps and permissions
- [docs/ads-setup.md](docs/ads-setup.md): Meta Ads, Google Ads, comments, spending safety and the sandbox
- [HANDOVER.md](HANDOVER.md): installation checklist and assistant prompt

## License

No open-source license is granted. See [LICENSE](LICENSE).
