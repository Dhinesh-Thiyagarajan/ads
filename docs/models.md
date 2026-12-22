# AI models

TwoByte Ads uses **open-weight models only** for client work, so a company's posts, comments and brand data never go to a closed AI provider. Every business can choose its own engines in **AI settings**, and `.env` sets the defaults for new businesses.

There are two ways to run them:

| | Text (plans, captions, comment replies, ad copy, insights) | Images (poster artwork) |
|---|---|---|
| **On one machine** (development, demos) | Ollama with `qwen3.5:4b` (about 3.3 GB, runs on a 4 GB GPU or CPU) | ComfyUI with SDXL 1.0 (6.94 GB), or an uploaded reference image |
| **On a GPU server** (production) | `Qwen/Qwen3.8-27B` served by vLLM or SGLang (FP8 about 31 GB) | ComfyUI with Qwen-Image-2512 (fp8 about 30 GB with its text encoder and VAE) |

All the models named here are released under Apache 2.0, except SDXL (CreativeML Open RAIL++-M).

## Text

### Ollama (on this machine)

```sh
ollama pull qwen3.5:4b
```

Set `TEXT_ENGINE=ollama`, `OLLAMA_BASE_URL` and `OLLAMA_MODEL` in `.env`, or choose **Ollama** in **AI settings**. The model field suggests the models Ollama has installed. TwoByte Ads turns off the model's "thinking" mode, validates every structured answer and retries malformed output.

Small models are slow on a laptop (about a minute per post on a GTX 1650) and less reliable at judgement calls, such as spotting sarcasm. Use them to develop and demo, not to serve clients.

### Model server (production)

Any server that speaks the OpenAI-compatible `/v1/chat/completions` API works: vLLM, SGLang, or a hosted open-model provider.

```sh
vllm serve Qwen/Qwen3.8-27B-FP8 --max-model-len 32768
```

Then set:

```
TEXT_ENGINE=server
MODEL_SERVER_BASE_URL=http://your-gpu-host:8000
MODEL_SERVER_MODEL=Qwen/Qwen3.8-27B-FP8
MODEL_SERVER_API_KEY=        # if the server requires one
```

TwoByte Ads asks for JSON-schema output, falls back to plain JSON mode if the server rejects it, and stops at once on authentication errors. A single L40S (48 GB) GPU, such as AWS `g6e.xlarge`, runs the 27B model in FP8.

**Per-company fine-tuning.** Train a small LoRA adapter on each company's own posts and results and serve the adapters on one shared base model (vLLM `--enable-lora`). Then put that company's adapter name in **Model or adapter name** in its AI settings. Each company's data trains only its own adapter: platform terms allow using a client's data on that client's behalf, not pooling it across clients.

## Images

TwoByte Ads asks the image model for artwork only. It adds the headline, logo, supporting copy, call to action and contact details itself in Chrome or Playwright Chromium, so poster text is always spelled correctly.

Choose the engine in **AI settings → Creative generation**:

- **ComfyUI (open image model).** Pick the model family, then the file names. The diffusion model field suggests the files ComfyUI has.
- **Use uploaded reference as artwork.** Uses the image from **Business profile → Reference image** without any image model. This is useful on machines with no suitable GPU.

### ComfyUI families

| Family | Files (ComfyUI folders) | Steps | Notes |
|---|---|---|---|
| `sdxl` | `checkpoints/sd_xl_base_1.0.safetensors` | 18 | Installed by `setup.sh --with-images`. Runs on 8 GB+ GPUs. |
| `qwen_image` | `diffusion_models/qwen_image_2512_fp8_e4m3fn.safetensors`, `text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors`, `vae/qwen_image_vae.safetensors` | 20 | Best quality and in-image text. Needs about 24 GB or more of GPU memory. |
| `z_image` | `diffusion_models/z_image_turbo_int8_convrot.safetensors` (6.2 GB), `text_encoders/qwen_3_4b_fp8_mixed.safetensors` (5.6 GB), `vae/ae.safetensors` | 8 | Tested on a 4 GB GTX 1650: about 3 minutes per image, much better than SDXL. Best choice for laptops. |

To install the local SDXL service after a text-only setup:

```sh
bash ./deployment/install-comfyui.sh
bash ./deployment/start-comfyui.sh
```

The installer checks the official SHA-256 hash and installs the tested ComfyUI revision under `.local/`. The service listens on `127.0.0.1:8188`.

The Qwen-Image and Z-Image graphs follow ComfyUI's published templates. They have not yet been run against a real GPU server, so check the first images when you set one up.

### Image themes

A theme sets the art style of the artwork: **Realistic photo, Anime, Cartoon, Infographic, 3D render, Watercolor, Flat minimal, Cinematic** and **Comic book** are built in (`backend/themes.py`). Clients choose one in **Generate content**, redraw one post in another theme from the post editor (**Image theme → Redraw in this theme**), and set a default in **Brand & media → Default image theme**. *Automatic* means no theme: the design direction sets the style, as before.

Each theme has three prompts:

| Part | Goes to | Example (Anime) |
|---|---|---|
| Style prompt | The start of the image prompt, where diffusion models weigh words most. It replaces the design direction's own style words. | `anime illustration, Japanese animation key visual, clean cel shading, crisp line art…` |
| Keep out | Added to the negative prompt (SDXL and Qwen-Image; Z-Image Turbo has no negative prompt) | `photo, photorealistic, realistic skin, 3d render…` |
| Text-model hint | The caption writer, so its `image_prompt` describes a scene that suits the style | `Describe an anime scene: the characters (age, outfit, pose, expression)…` |

The design direction still chooses the poster layout and the artwork's shape. The "no text in the artwork" rule applies to every theme, infographics included, because the app adds the words itself.

Admins manage themes under **Image themes** in the admin console: add a theme, rewrite a built-in theme's prompts (and **Reset to original**), or archive a theme to hide it from clients. Posts that already use an archived theme still draw in it. Themes are shared by every client.

### Reference images

Upload an optional subject photo or illustration in **Business profile → Reference image**. ComfyUI can use it as an image-to-image reference, and the reference strength controls how closely the model follows it. Use **Design direction** in the draft editor to change the layout, save, and click **Regenerate image**.

## Checking a setup

In **AI settings**, change anything and press **Test these settings** before saving. It reports whether the text model is installed or served and whether the image model files are present. Then press **Save AI settings**.

## Claude (personal testing only)

A `claude` engine runs text and simple vector artwork through a signed-in Claude Code CLI on a personal Claude plan. It is there for the developer's own experiments only and must not be used for client work.

[Qwen3.5 in Ollama](https://ollama.com/library/qwen3.5) · [Qwen3.8-27B](https://huggingface.co/Qwen/Qwen3.8-27B) · [Qwen-Image-2512](https://huggingface.co/Qwen/Qwen-Image-2512) · [Z-Image](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) · [SDXL](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0) · [ComfyUI](https://docs.comfy.org/installation/manual_install) · [vLLM](https://docs.vllm.ai)
