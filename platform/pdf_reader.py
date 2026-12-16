"""Print the text of a PDF given on standard input. fitcheck.pdf_text runs this as its own short-lived process.

Resumes come from strangers: a broken or hostile file may hang or eat memory, and here that costs one process, not the site.
"""
import io
import sys

PAGES, CHARS, MEMORY = 15, 20000, 300 * 1024 * 1024


def main():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    except (ImportError, ValueError, OSError):
        pass  # not supported on this system (macOS): the time limit still applies
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()))
    if reader.is_encrypted:
        reader.decrypt("")  # many PDFs are locked against editing only and open without a password
    out, size = [], 0
    for i, page in enumerate(reader.pages):
        if i >= PAGES or size >= CHARS:
            break
        try:
            t = page.extract_text() or ""
        except Exception:  # one odd page shouldn't lose the others
            continue
        out.append(t)
        size += len(t)
    sys.stdout.buffer.write("\n".join(out)[:CHARS].encode("utf-8", "ignore"))


if __name__ == "__main__":
    main()
