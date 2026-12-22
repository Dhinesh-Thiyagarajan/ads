"""Remove the background from a photo, on this computer: nothing is sent to an outside service.

The model is IS-Net (github.com/xuebinqin/DIS, Apache 2.0). Its 170 MB file is downloaded once, the first time
it is needed, or ahead of time with: python -m backend.cutout
"""

import hashlib
import threading

import httpx
from PIL import Image, ImageChops

from . import core, media

MODEL = core.ROOT / ".local/models/isnet-general-use.onnx"
URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx"
SHA256 = "60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a"
SIZE = 1024
# One at a time: each run takes about a gigabyte of memory.
LOCK = threading.Lock()


def download():
    """Fetch the model unless it is already here. The file only gets its name once it is complete and unchanged."""
    if MODEL.is_file():
        return
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    part, digest = MODEL.with_suffix(".part"), hashlib.sha256()
    with httpx.stream("GET", URL, follow_redirects=True, timeout=60) as reply, part.open("wb") as file:
        reply.raise_for_status()
        for chunk in reply.iter_bytes(1 << 20):
            digest.update(chunk)
            file.write(chunk)
    if digest.hexdigest() != SHA256:
        part.unlink()
        raise OSError("The downloaded model is damaged.")
    part.replace(MODEL)


def mask(image):
    """How much of each pixel belongs to the subject, as a greyscale image of the same size."""
    import numpy as np  # these load slowly and are only needed here
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 4
    options.enable_cpu_mem_arena = False
    # Loaded for each picture, so its memory is free again for the text and image models.
    session = onnxruntime.InferenceSession(str(MODEL), options, providers=["CPUExecutionProvider"])
    pixels = np.asarray(image.convert("RGB").resize((SIZE, SIZE), Image.Resampling.LANCZOS), dtype=np.float32)
    pixels = pixels / max(float(pixels.max()), 1) - .5
    found = session.run(None, {session.get_inputs()[0].name: pixels.transpose(2, 0, 1)[None]})[0][0, 0]
    found = (found - found.min()) / max(float(found.max() - found.min()), 1e-6)
    return Image.fromarray((found * 255).astype("uint8")).resize(image.size, Image.Resampling.LANCZOS)


def remove_background(image, crop=False):
    """The image with everything but its subject see-through. crop also trims the empty edges."""
    image = image.convert("RGBA")
    image.thumbnail((2000, 2000))
    try:
        with LOCK:
            download()
            alpha = mask(image)
    except (ImportError, OSError, httpx.HTTPError) as exc:
        raise media.ImageServiceError("The background remover isn't available. Check the server's internet connection and try again.") from exc
    alpha = ImageChops.multiply(alpha, image.getchannel("A"))
    box = alpha.point(lambda value: 255 if value > 40 else 0).getbbox()
    if not box:
        raise media.ImageServiceError("No clear subject was found in this picture.")
    image.putalpha(alpha)
    return image.crop(box) if crop else image


if __name__ == "__main__":
    download()
    print("The background remover is ready.")
