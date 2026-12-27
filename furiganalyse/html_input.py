"""
Safe conversion of untrusted HTML files to EPUB.

When writing an EPUB, pandoc embeds whatever images, stylesheets and cover the document refers to,
including local files and URLs. For an uploaded file, that would let anyone read files from the server.
"""

import json
import logging
import re
from typing import Any

import pypandoc

# Images embedded in the document itself are the only ones that do not require fetching anything
EMBEDDED_IMAGE_PATTERN = re.compile(r"data:image/(png|jpe?g|gif|webp);base64,", re.IGNORECASE)

# Other metadata fields can refer to files, e.g., "css" or "cover-image"
SAFE_METADATA_FIELDS = {"title", "author", "date", "lang"}


def convert_untrusted_html_to_epub(inputfile: str, outputfile: str) -> None:
    # The sandbox prevents pandoc from accessing any other file while parsing
    document = json.loads(
        pypandoc.convert_file(inputfile, "json", format="html", extra_args=["--sandbox"])
    )
    document["meta"] = {
        key: value for key, value in document["meta"].items() if key in SAFE_METADATA_FIELDS
    }
    document = remove_external_resources(document)
    pypandoc.convert_text(json.dumps(document), "epub", format="json", outputfile=outputfile)


def remove_external_resources(node: Any) -> Any:
    """
    Remove from a pandoc AST the elements that would make pandoc read a file or fetch a URL:
    images are replaced by their description, and raw markup is dropped.
    """
    if isinstance(node, dict):
        return {key: remove_external_resources(value) for key, value in node.items()}
    if not isinstance(node, list):
        return node

    new_nodes = []
    for child in node:
        node_type = child.get("t") if isinstance(child, dict) else None
        if node_type in {"RawInline", "RawBlock"}:
            continue
        if node_type == "Image":
            _, description, (url, _) = child["c"]
            if not EMBEDDED_IMAGE_PATTERN.match(url):
                logging.info("Removing an external image from the HTML input")
                new_nodes.extend(remove_external_resources(description))
                continue
        new_nodes.append(remove_external_resources(child))
    return new_nodes
