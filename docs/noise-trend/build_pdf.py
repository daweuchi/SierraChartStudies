#!/usr/bin/env python3
"""Render docs/noise-trend/SPEC.md (plus optional --append files) to PDF.

Pipeline: Markdown -> standalone HTML (pdf.css embedded) -> headless
Chromium --print-to-pdf. A TOC over the h2/h3 headings is inserted after
the title block, and the PDF title metadata comes from <title>.
"""

import argparse
import html as htmlmod
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SPEC = os.path.join(SCRIPT_DIR, "SPEC.md")
DEFAULT_OUT = os.path.join(SCRIPT_DIR, "NoiseTrend-Spec.pdf")
CHROMIUM = "/usr/bin/chromium"

_HEADING_RE = re.compile(r"<(h[23])>(.*?)</\1>", re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


def slugify(text):
    slug = _TAG_RE.sub("", text).lower()
    slug = re.sub(r"[^a-z0-9\s-]", "", slug)
    slug = re.sub(r"[\s]+", "-", slug.strip())
    slug = re.sub(r"-{2,}", "-", slug)
    return slug or "section"


def make_markdown():
    from markdown_it import MarkdownIt

    md = MarkdownIt().enable("table")
    try:
        import mdit_py_plugins.anchors as anchors_mod

        plugin = (
            getattr(anchors_mod, "anchors_plugin", None)
            or getattr(anchors_mod, "anchor_plugin", None)
            or getattr(anchors_mod, "anchors", None)
        )
        if plugin is not None:
            try:
                md.use(plugin)
            except Exception:
                pass
    except ImportError:
        pass
    return md


def ensure_heading_ids(body):
    """Add id anchors to h2/h3 headings missing one; return (body, heads)."""
    seen = {}

    def repl(match):
        tag, inner = match.group(1), match.group(2)
        base = slugify(inner)
        n = seen.get(base, 0)
        seen[base] = n + 1
        return '<%s id="%s">%s</%s>' % (tag, base if n == 0 else "%s-%d" % (base, n), inner, tag)

    body = _HEADING_RE.sub(repl, body)
    heads = [
        (m.group(1), m.group(2), _TAG_RE.sub("", m.group(3)).strip())
        for m in re.finditer(r'<(h[23]) id="([^"]+)">(.*?)</\1>', body, re.DOTALL)
    ]
    return body, heads


def build_toc(heads):
    items = []
    for level, ident, text in heads:
        cls = "toc-h2" if level == "h2" else "toc-h3"
        items.append(
            '<li class="%s"><a href="#%s">%s</a></li>'
            % (cls, htmlmod.escape(ident, quote=True), htmlmod.escape(text))
        )
    return (
        '<nav class="toc"><p class="toc-title">Contents</p><ul>\n'
        + "\n".join(items)
        + "\n</ul></nav>"
    )


def mark_title_block(body):
    """Tag the first table (the document metadata table) as a title block."""
    return body.replace("<table>", '<table class="title-block">', 1)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Build the NoiseTrend spec PDF from SPEC.md."
    )
    parser.add_argument("--spec", default=DEFAULT_SPEC)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--html", default=None, help="Keep the standalone HTML here.")
    parser.add_argument(
        "--append", nargs="*", default=[], help="Extra FILE.md documents to append."
    )
    args = parser.parse_args(argv)

    with open(os.path.join(SCRIPT_DIR, "pdf.css"), encoding="utf-8") as f:
        css = f.read()
    with open(args.spec, encoding="utf-8") as f:
        spec_md = f.read()

    title = None
    for line in spec_md.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break
    if not title:
        title = "NoiseTrend Specification"

    md = make_markdown()
    body = mark_title_block(md.render(spec_md))
    for extra in args.append:
        with open(extra, encoding="utf-8") as f:
            extra_md = f.read()
        body += '<section class="appendix">\n' + md.render(extra_md) + "</section>\n"

    body, heads = ensure_heading_ids(body)
    toc = build_toc(heads)
    if "<hr />" in body:
        body = body.replace("<hr />", "<hr />\n" + toc, 1)
    elif "<hr/>" in body:
        body = body.replace("<hr/>", "<hr/>\n" + toc, 1)
    else:
        body = re.sub(r"(<h2 )", toc + r"\1", body, count=1)

    document = (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>%s</title>\n'
        "<style>\n%s\n</style>\n</head>\n<body>\n<main>\n%s\n</main>\n</body>\n</html>\n"
        % (htmlmod.escape(title), css, body)
    )

    html_path = args.html
    tmpdir = None
    if not html_path:
        tmpdir = tempfile.mkdtemp(prefix="noisetrend-spec-")
        html_path = os.path.join(tmpdir, "spec.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(document)

    out_pdf = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_pdf), exist_ok=True)
    profile = tempfile.mkdtemp(prefix="noisetrend-chromium-")
    file_url = "file://" + urllib.parse.quote(os.path.abspath(html_path))
    cmd = [
        CHROMIUM,
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        "--no-pdf-header-footer",
        "--virtual-time-budget=10000",
        "--user-data-dir=" + profile,
        "--print-to-pdf=" + out_pdf,
        file_url,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    finally:
        shutil.rmtree(profile, ignore_errors=True)
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        return 1
    if not os.path.exists(out_pdf):
        sys.stderr.write("Chromium did not write %s\n" % out_pdf)
        return 1
    print("Wrote %s" % out_pdf)
    if args.html:
        print("Wrote %s" % os.path.abspath(args.html))
    return 0


if __name__ == "__main__":
    sys.exit(main())
