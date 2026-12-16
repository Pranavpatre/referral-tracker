"""Profile photos: every one is re-made as a small square JPEG, so nothing hidden in the original (location, camera) is kept."""
import io
import re
import secrets
import urllib.parse
import urllib.request

import store

SIZE = 480
MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 50_000_000
NAME_RE = re.compile(r"[0-9a-f]{32}\.jpg")


def folder():
    d = store.data_dir() / "photos"
    d.mkdir(exist_ok=True)
    return d


def square(data):
    """JPEG bytes from an uploaded JPG, PNG or WebP. Raises ValueError with a message for the person."""
    from PIL import Image, ImageOps
    if len(data) > MAX_BYTES:
        raise ValueError("The photo is larger than 5 MB.")
    try:
        im = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP"))
        if im.width * im.height > MAX_PIXELS:  # checked before the pixels are read
            raise ValueError("That photo is too large. Use one under 50 megapixels.")
        im.draft("RGB", (SIZE * 2, SIZE * 2))
        im = ImageOps.exif_transpose(im).convert("RGBA")
        paper = Image.new("RGBA", im.size, "white")
        paper.alpha_composite(im)
        # A little above the middle, where faces usually are.
        im = ImageOps.fit(paper.convert("RGB"), (SIZE, SIZE), Image.LANCZOS, centering=(0.5, 0.35))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=86, optimize=True)
        return out.getvalue()
    except ValueError:
        raise
    except Exception:
        raise ValueError("That photo couldn't be read. Use a JPG, PNG or WebP picture.") from None


def save(user_id, data):
    """Make this the person's photo, replacing the old one."""
    jpg = square(data)
    name = secrets.token_hex(16) + ".jpg"
    (folder() / name).write_bytes(jpg)
    remove(user_id)
    store.run("UPDATE users SET photo_file = ? WHERE id = ?", (name, user_id))


def remove(user_id):
    r = store.q("SELECT photo_file FROM users WHERE id = ?", (user_id,), one=True)
    store.run("UPDATE users SET photo_file = '' WHERE id = ?", (user_id,))
    if r and NAME_RE.fullmatch(r["photo_file"] or ""):
        (folder() / r["photo_file"]).unlink(missing_ok=True)


def _linkedin_host(url):
    u = urllib.parse.urlsplit(url or "")
    return u.scheme == "https" and (u.hostname or "").endswith(".licdn.com")


def from_linkedin(user_id, url):
    """Save the photo LinkedIn's sign-in gave us. Its link expires, so the picture itself is kept. True if saved."""
    if not _linkedin_host(url):
        return False
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "RefSort"}), timeout=8) as r:
            if not _linkedin_host(r.geturl()):
                return False
            data = r.read(MAX_BYTES + 1)
        save(user_id, data)
        return True
    except Exception:
        return False
