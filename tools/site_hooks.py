# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
"""MkDocs hooks for the VirtRigaud site.

- VIRTRIGAUD_VERSION is the only place the release is written. Pages say
  {{ version }} (v1.2.3) or {{ chart_version }} (1.2.3).
- Tables say [[yes]], [[no]] or [[limits: Source must be off]]. Each becomes the
  shape and the word of the design system, so a colour never stands alone.
- Templates link to a page by its source file: {{ "docs/index.md" | to }}. A
  missing page is a warning, and the strict build fails on it.
"""

import logging
import re
from pathlib import Path

from jinja2 import pass_context
from mkdocs.utils import normalize_url

log = logging.getLogger("mkdocs.plugins.site_hooks")
ROOT = Path(__file__).resolve().parent.parent

STATES = {"yes": ("ready", "Yes"), "limits": ("warning", "With limits"), "no": ("idle", "No")}
STATE_TOKEN = re.compile(r"\[\[(yes|limits|no)(?::\s*([^\]]+))?\]\]")
VARIABLE = re.compile(r"\{\{\s*(version|chart_version)\s*\}\}")

_files = None


def state(kind, text=None):
    tone, word = STATES[kind]
    return f'<span class="vr-status vr-tone-{tone}">{(text or word).strip()}</span>'


def on_config(config, **_):
    version = (ROOT / "VIRTRIGAUD_VERSION").read_text().strip()
    if not re.fullmatch(r"v\d+\.\d+\.\d+", version):
        raise SystemExit(f"VIRTRIGAUD_VERSION must hold a release tag such as v1.2.3, not {version!r}")
    config.extra["release"] = {"version": version, "chart_version": version[1:]}
    return config


def on_files(files, config, **_):
    global _files
    _files = files
    return files


def on_page_markdown(markdown, page, config, **_):
    release = config.extra["release"]
    markdown = VARIABLE.sub(lambda m: release[m.group(1)], markdown)
    return STATE_TOKEN.sub(lambda m: state(m.group(1), m.group(2)), markdown)


def breakable(match):
    """Let a long name in a table cell wrap after . / _ - : or before a capital."""
    if len(match.group(1)) < 16:
        return match.group(0)
    parts = re.split(r"(&[^;\s]+;)", match.group(1))
    parts[::2] = [re.sub(r"(?<=[./_:=-])(?=\w)|(?<=[a-z])(?=[A-Z])", "<wbr>", part) for part in parts[::2]]
    return f"<code>{''.join(parts)}</code>"


def on_page_content(html, **_):
    html = re.sub(
        r"<t[dh]\b.*?</t[dh]>",
        lambda cell: re.sub(r"<code>([^<]+)</code>", breakable, cell.group(0)),
        html,
        flags=re.S,
    )
    # The title of a code block ("Terminal") is noise in a search result.
    return html.replace('<span class="filename">', '<span class="filename" data-search-exclude>')


def on_env(env, config, files, **_):
    @pass_context
    def to(context, target):
        path, _, anchor = target.partition("#")
        file = files.get_file_from_path(path)
        page = context.get("page")
        if file is None:
            log.warning("A template links to '%s', which does not exist", path)
            return target
        url = normalize_url(file.url, page=page, base=context.get("base_url", ""))
        return f"{url}#{anchor}" if anchor else url

    env.filters["to"] = to
    env.globals["state"] = state
    env.globals["release"] = config.extra["release"]
    return env


def on_post_page(output, page, config, **_):
    """Product pages and documentation share one theme; a class tells them apart."""
    kind = "site-page" if page.meta.get("template") else "docs-page"
    return output.replace("<body ", f'<body class="{kind}" ', 1)


def on_post_template(output, template_name, **_):
    """The 404 page is a template without a page, so it needs the class here."""
    return output.replace("<body ", '<body class="site-page" ', 1) if template_name == "404.html" else output
