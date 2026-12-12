#!/usr/bin/env python3
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
"""Check every VirtRigaud manifest on the site against the release's own CRDs.

Usage: tools/check_examples.py VIRTRIGAUD_DIR

Reads src/examples/**/*.yaml, the YAML blocks of src/**/*.md and the templates
in overrides/. A field that the CRD does not have is an error: the API server
would drop it without a word. A block that is only a fragment (no apiVersion
and kind) is skipped, and one that leaves out required fields on purpose says
"as usual" or "# ..." in a comment.
"""

import html
import re
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
CRDS = Path(sys.argv[1]) / "config/crd/bases"
GROUP = "infra.virtrigaud.io/"
VERSION = (ROOT / "VIRTRIGAUD_VERSION").read_text().strip()


def strict(schema):
    """Refuse unknown fields, as kubectl --validate=strict does."""
    if not isinstance(schema, dict):
        return schema
    schema = dict(schema)
    if "properties" in schema:
        schema["properties"] = {k: strict(v) for k, v in schema["properties"].items()}
        if not schema.get("x-kubernetes-preserve-unknown-fields"):
            schema.setdefault("additionalProperties", False)
    for key in ("items", "additionalProperties"):
        if isinstance(schema.get(key), dict):
            schema[key] = strict(schema[key])
    if schema.pop("x-kubernetes-int-or-string", None):
        schema.pop("anyOf", None)
        schema["type"] = ["integer", "string"]
    return schema


validators = {}
for file in CRDS.glob("*.yaml"):
    crd = yaml.safe_load(file.read_text())
    if not crd or crd.get("kind") != "CustomResourceDefinition":
        continue
    for version in crd["spec"]["versions"]:
        schema = strict(version["schema"]["openAPIV3Schema"])
        schema["properties"]["metadata"] = {"type": "object"}
        validators[(GROUP + version["name"], crd["spec"]["names"]["kind"])] = Draft202012Validator(schema)
if not validators:
    sys.exit(f"No CRDs in {CRDS}")


def blocks():
    for file in sorted((ROOT / "src/examples").rglob("*.yaml")):
        yield file, 1, file.read_text()
    for file in sorted((ROOT / "src").rglob("*.md")):
        text = file.read_text()
        for m in re.finditer(r"^([ \t]*)```ya?ml[^\n]*\n(.*?)^\1```", text, re.M | re.S):
            body = re.sub(rf"^{m.group(1)}", "", m.group(2), flags=re.M)
            yield file, text.count("\n", 0, m.start()) + 1, body
    for file in sorted((ROOT / "overrides").rglob("*.html")):
        text = file.read_text()
        for m in re.finditer(r'term\("[^"]*\.yaml[^"]*"\) %\}(.*?)\{% endcall', text, re.S):
            yield file, text.count("\n", 0, m.start()) + 1, html.unescape(re.sub(r"<[^>]+>", "", m.group(1)))


checked, problems = 0, []
for file, line, text in blocks():
    where = f"{file.relative_to(ROOT)}:{line}"
    text = re.sub(r"\{\{\s*(release\.)?version\s*\}\}", VERSION, text)
    text = re.sub(r"\{\{\s*(release\.)?chart_version\s*\}\}", VERSION[1:], text)
    partial = re.search(r"#.*(as usual|\.\.\.|type, endpoint)", text)
    try:
        documents = list(yaml.safe_load_all(text))
    except yaml.YAMLError as error:
        problems.append(f"{where}: not YAML: {str(error).splitlines()[0]}")
        continue
    for document in documents:
        if not isinstance(document, dict) or not str(document.get("apiVersion", "")).startswith(GROUP):
            continue
        kind = document.get("kind")
        validator = validators.get((document["apiVersion"], kind))
        if validator is None:
            problems.append(f"{where}: no kind {kind} in {document['apiVersion']}")
            continue
        checked += 1
        for error in validator.iter_errors(document):
            if partial and error.validator == "required":
                continue
            path = ".".join(str(p) for p in error.absolute_path)
            problems.append(f"{where}: {kind} {path}: {error.message[:200]}")

print("\n".join(problems))
print(f"{checked} manifests checked, {len(problems)} problems")
sys.exit(1 if problems else 0)
