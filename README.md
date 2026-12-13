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
| **Approval queue** | Every draft waits for review. Edit the caption or design, regenerate the caption or image, approve, reject, and pick the account and time to publish. |
| **Content calendar** | Month view of planned, approved, scheduled and published posts. |
| **Publishing** | Scheduled publishing to Facebook Pages, Instagram professional accounts and LinkedIn, with retries. Unclear platform responses are held for a person to check instead of being re-sent. |
| **Comments** | Pulls comments from Facebook and Instagram and sorts them into praise, doubts, registration, pricing and fees, complaints, spam and other. Praise and simple questions are answered automatically, registration, pricing and complaints are drafted for you to approve, and spam is hidden. |
| **Ads** | Promotes approved posts on Meta (Facebook and Instagram) and Google Ads. The AI writes the ad copy; the owner approves it; spending stays inside a monthly cap and a maximum daily budget. |
| **Analytics** | Likes, shares and comments for every published post. |
| **Insights and learning** | Ranks posts against the typical post on each platform, works out what makes the best ones work, and feeds that guidance back into new drafts. Every change to the guidance can be undone. |
| **Teams and businesses** | One login can manage several businesses. Each business has owners and editors; only owners can change AI settings, spending and approvals of ads. |
| **Sandbox** | Simulated ad accounts and test comments, for trying the whole workflow without real accounts or spending money. |

## Safety rules built in

- **Approval is tied to a version.** Editing an approved post or campaign cancels its approval.
- **No surprise spending.** An ad campaign is approved only if its whole budget fits in what is left of the monthly cap. Live campaigns pause when the month's spend reaches the cap, and Meta ad sets use lifetime budgets with an end date so Meta itself stops at the total.
- **Careful auto-replies.** The AI replies on its own only to praise and simple doubts, only when it is confident and the comment isn't negative, and only up to an hourly limit. Everything else waits for a person.
- **Verified facts only.** Generated posts and replies may use only the facts saved in the business profile.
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
| `ALLOW_REGISTRATION` | Set to `false` to stop new sign-ups. |
| `TEXT_ENGINE` | `ollama`, `server` or `claude` (personal testing only). |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Local text model. |
| `OLLAMA_NUM_GPU` | Optional. How many model layers Ollama puts on the GPU. Leave empty to let Ollama decide; `24` is fastest and stable for `qwen3.5:9b` on a 4 GB card. |
| `MODEL_SERVER_BASE_URL`, `MODEL_SERVER_MODEL`, `MODEL_SERVER_API_KEY` | OpenAI-compatible open-model server for production. |
| `IMAGE_ENGINE` | `comfyui`, `template` (uploaded reference image) or `claude` (personal testing only). |
| `COMFYUI_BASE_URL`, `COMFYUI_FAMILY`, `COMFYUI_MODEL` | Image service, model family (`sdxl`, `qwen_image`, `z_image`) and model file. |
| `META_APP_ID`, `META_APP_SECRET`, `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET` | Social platform apps, for connecting accounts. |
| `GOOGLE_ADS_*` | Google Ads API access. Meta Ads reuses the Meta app. |
| `PUBLIC_MEDIA_ORIGIN` | Public HTTPS address for images. Instagram has to be able to download each poster. |
| `SANDBOX_MODE` | `true` enables simulated ad accounts and test comments. Turn it off in production. |

Restart the API and workers after changing `.env`.

## Connecting social and ad accounts

1. Create a Meta app (Facebook Pages and Instagram) and a LinkedIn app, and put their IDs and secrets in `.env`. **[docs/social-setup.md](docs/social-setup.md)** lists the permissions and callback URLs.
2. For ads, set up Meta Ads and Google Ads access as in **[docs/ads-setup.md](docs/ads-setup.md)**.
3. In the app, open **Social accounts** and **Ads** and connect the accounts. Instagram also needs `PUBLIC_MEDIA_ORIGIN` so it can fetch the images.

To try everything first without real accounts, set `SANDBOX_MODE=true`, connect **Sandbox Meta Ads** on the Ads page, and add comments with **Try it with a test comment** on the Comments page.

## Using the app

1. **Business profile.** Describe the business, its audience, goals and verified facts. Add a logo and, optionally, a reference image.
2. **AI settings.** Choose the models. Press **Test these settings**, then **Save AI settings**.
3. **Generate content** from the overview, or let the schedule fill the calendar.
4. **Approval queue.** Review each draft, edit or regenerate it, then approve it and pick the account and time.
5. **Content calendar.** See what is going out and when.
6. **Comments.** Check the *Needs reply* tab. Edit a suggested reply and send it, or skip it. **Reply settings** controls auto-replies.
7. **Ads.** Set the monthly cap and maximum daily budget, choose a post and goal, review the AI's ad copy and approve it.
8. **Analytics** and **Insights.** See what worked. Press **Analyse now** to update the guidance used for new drafts.

## Tests

```sh
# Backend: 38 tests, run in a temporary PostgreSQL schema and never touching your data
python -m unittest backend.tests.test_platform backend.tests.test_growth backend.tests.test_models

# Frontend type-check and production build
npm --prefix frontend run build

# Browser tests: need the app running; they create (and leave) test accounts
POSTROOM_BROWSER_CHANNEL=chrome npm --prefix frontend run test
```

On Windows use `.venv\Scripts\python`. The tests use simulated platform responses; they never publish to a real account or spend money.

## Project layout

```
backend/
  app.py             API: accounts, businesses, posts, approvals, AI settings
  growth_api.py      API: comments, ads, insights
  ai.py              Text engines (Ollama, model server, Claude) and prompts
  creative.py        Poster layout and design directions
  media.py           ComfyUI image workflows (SDXL, Qwen-Image, Z-Image)
  social.py          Facebook, Instagram and LinkedIn publishing, metrics, comments
  ads.py             Meta Ads and Google Ads, plus the sandbox
  growth.py          Comment sorting and replies, spend tracking, learning
  workers.py         scheduler, generation, publication and growth workers
  workflow.py        Post edits, approvals, rejections and regeneration requests
  schemas.py         Request and settings validation
  core.py            Database, sessions, migrations, audit log
  sql/               Database migrations
  tests/             Backend tests
frontend/
  src/               React app (app.tsx, manage.tsx, growth.tsx, data.ts, styles.css)
  posters/           Chrome-based poster renderer
  tests/             Playwright browser tests
deployment/          Database and ComfyUI setup helpers
docs/                Model, social and ads setup guides
```

## Project status

**Working and tested:** account and business setup, content planning and generation, posters, the approval queue and editor, the calendar, comment sorting and replies, ad campaigns with caps and approval, analytics, insights and learning. All of these run end to end in sandbox mode with local open models, and were checked in Chrome with a demo tuition academy on a 4 GB laptop GPU (posts and posters, test comments, a sandbox Meta ad from draft to live).

**Built but not yet tried against the live platforms:** publishing to Facebook, Instagram and LinkedIn, account sign-in (OAuth), pulling real comments and metrics, and real Meta and Google ad campaigns. They pass tests against simulated platform responses, but expect some fixes on the first real run.

**Planned:** hosting on a cloud GPU (text and image models on a server that runs for a set window each day), importing a company's past posts and results, and per-company fine-tuning.

## Further documentation

- [docs/models.md](docs/models.md): AI models, sizes, servers and image workflows
- [docs/social-setup.md](docs/social-setup.md): Facebook, Instagram and LinkedIn apps and permissions
- [docs/ads-setup.md](docs/ads-setup.md): Meta Ads, Google Ads, comments, spending safety and the sandbox
- [HANDOVER.md](HANDOVER.md): installation checklist and assistant prompt

## License

No open-source license is granted. See [LICENSE](LICENSE).
