"""Gemini File Search adapter. One dedicated store is the durable sync manifest."""
import io
import re
import time
from collections import defaultdict

from google import genai
from google.genai import types

CHUNK = 300
OVERLAP = 60
OWNER = "q9m9"
ACCEPTED_OWNERS = {OWNER, "q7m4"}  # Read documents indexed before the rename.


class Store:
    def __init__(self, key, name):
        if not key or not re.fullmatch(r"fileSearchStores/[\w-]+", name):
            raise ValueError("missing Gemini key or invalid File Search store name")
        self.client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=90000))
        self.name = name
        self.documents = self.client.file_search_stores.documents

    def inventory(self):
        groups = defaultdict(list)
        for doc in self.documents.list(parent=self.name):
            attrs = {entry.key: entry.string_value for entry in doc.custom_metadata or []}
            if (attrs.get("owner") not in ACCEPTED_OWNERS or not attrs.get("article", "").isdigit()
                    or not re.fullmatch("[a-f0-9]{64}", attrs.get("sha256", ""))
                    or not doc.name.startswith(self.name + "/documents/")):
                raise RuntimeError("dedicated store required, unmanaged document found")
            state = {"STATE_ACTIVE": "completed", "STATE_FAILED": "failed",
                     "STATE_PENDING": "in_progress"}.get(doc.state)
            if not state:
                raise RuntimeError("unknown document state")
            groups[int(attrs["article"])].append(dict(id=doc.name, status=state, attributes=attrs,
                                                      size=doc.size_bytes))
        return groups

    def upload(self, doc, stats):
        metadata = {"owner": OWNER, "article": str(doc.id), "sha256": doc.digest}
        metadata.update({key: str(value) for key, value in doc.structure.items()})
        operation = self.client.file_search_stores.upload_to_file_search_store(
            file_search_store_name=self.name, file=io.BytesIO(doc.text.encode()),
            config=types.UploadToFileSearchStoreConfig(
                display_name=f"{doc.id}-{doc.digest[:12]}.md", mime_type="text/markdown",
                custom_metadata=[{"key": k, "string_value": v} for k, v in metadata.items()],
                chunking_config={"white_space_config": {
                    "max_tokens_per_chunk": CHUNK, "max_overlap_tokens": OVERLAP}}))
        stats["uploaded"] += 1
        deadline = time.monotonic() + 300
        while not operation.done and time.monotonic() < deadline:
            time.sleep(3)
            operation = self.client.operations.get(operation)
        if not operation.done or operation.error or not operation.response:
            raise RuntimeError("Gemini import failed or timed out")
        name = operation.response.document_name
        if not name:
            raise RuntimeError("import returned no document identifier")
        if "/" not in name:
            name = self.name + "/documents/" + name
        if not name.startswith(self.name + "/documents/"):
            raise RuntimeError("unexpected import destination")
        return dict(id=name, status="in_progress", attributes=metadata)

    def wait(self, item):
        for _ in range(60):
            doc = self.documents.get(name=item["id"])
            if doc.state == "STATE_ACTIVE":
                return
            if doc.state != "STATE_PENDING":
                raise RuntimeError("document indexing failed")
            time.sleep(3)
        raise RuntimeError("indexing timeout")

    def verify(self, doc, name):
        record = self.documents.get(name=name)
        attrs = {entry.key: entry.string_value for entry in record.custom_metadata or []}
        if (record.state != "STATE_ACTIVE" or attrs.get("sha256") != doc.digest
                or attrs.get("article") != str(doc.id) or attrs.get("owner") not in ACCEPTED_OWNERS):
            raise RuntimeError("active document metadata mismatch")

    def detach(self, item):
        self.documents.delete(name=item["id"], config={"force": True})
