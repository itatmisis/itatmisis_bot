"""One-shot, resource-limited image decoder. No credentials, files or network needed."""

from __future__ import annotations

import io
import json
import sys
import warnings

MAX_PHOTO_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 12_000_000


def decode_photo(data: bytes) -> list[str]:
    from PIL import Image
    from pyzbar import zbar_library

    # Minimal Alpine has neither a glibc ldconfig cache nor gcc/ld, so ctypes'
    # discovery returns None even though apk's libzbar is installed. Let the
    # dynamic loader resolve its fixed SONAME; never use a user-provided path.
    if sys.platform == "linux" and not zbar_library.find_library("zbar"):
        zbar_library.find_library = (
            lambda name: "libzbar.so.0" if name == "zbar" else None
        )
    from pyzbar.pyzbar import ZBarSymbol, decode

    if not data or len(data) > MAX_PHOTO_BYTES:
        raise ValueError("invalid_size")
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as original:
            if original.width * original.height > MAX_PIXELS:
                raise ValueError("invalid_size")
            if getattr(original, "n_frames", 1) != 1:
                raise ValueError("animated_image")
            image = original.convert("L")
    image.thumbnail((2600, 2600))
    codes = decode(image, symbols=[ZBarSymbol.QRCODE])
    # Bounded output, including unrelated codes: never silently pick one of several.
    return [code.data.decode("utf-8", errors="replace")[:2048] for code in codes[:8]]


def main() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024,) * 2)
    result: dict[str, list[str] | str]
    try:
        result = {"codes": decode_photo(sys.stdin.buffer.read(MAX_PHOTO_BYTES + 1))}
    except (ImportError, OSError) as error:
        # Missing native library is an installation error, not an unreadable QR.
        result = {
            "error": "unavailable" if isinstance(error, ImportError) else "invalid"
        }
    except Exception:
        result = {"error": "invalid"}
    sys.stdout.write(json.dumps(result))


if __name__ == "__main__":
    main()
