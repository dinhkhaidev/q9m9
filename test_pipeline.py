import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from evaluate import check_citations, check_response
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import main
from provider import Store
from source import Document, ENDPOINT, ORIGIN, YOUTUBE, catalog, normalize, select_articles
from sync import synchronize


def article():
    return dict(id=42, title="Device setup", locale="en-us", draft=False,
                updated_at="2026-09-01T00:00:00Z", html_url=ORIGIN + "/hc/en-us/articles/42",
                body="""<nav>Junk</nav><h2>Connect your screen</h2>
                <p>Make sure your device is connected to the internet before you start.
                Select the matching application and follow the steps below to finish setup.</p>
                <ol><li>Open <a href="/guide">settings</a></li><li>Save changes</li></ol>
                <pre><code>device.connect()<br>  save()</code></pre>
                <h3><strong><img src="/screen" alt="Pairing code"></strong></h3>
                <table><tr><th>Mode</th><th>Result</th></tr>
                <tr><td>Public</td><td>Visible</td></tr></table>
                <blockquote>Warning: keep the code private.</blockquote>""")


class SourceTests(unittest.TestCase):
    def test_selection_survives_missing_guide_and_timestamp_ties(self):
        rows = [dict(article(), id=i) for i in range(1, 32)]
        page = dict(count=len(rows), page=1, articles=rows, next_page=None)
        articles = catalog(Mock(return_value=Mock(**{"json.return_value": page})))
        expected = set(range(2, 32))
        self.assertEqual(select_articles(articles), expected)
        self.assertEqual(select_articles(dict(reversed(articles.items()))), expected)
        articles[YOUTUBE] = dict(article(), id=YOUTUBE, updated_at="2020-01-01T00:00:00Z")
        self.assertEqual(select_articles(articles), expected | {YOUTUBE})

    def test_relative_targets_include_query_fragment_and_parent_path(self):
        row = article()
        row["body"] += ('<a href="../help?q=a&amp;b=2#step">Parent</a>'
                        '<a href="#save">Jump</a><a href="javascript:void(0)">Ignore</a>')
        text = normalize(row).text
        self.assertIn(f"[Parent]({ORIGIN}/hc/en-us/help?q=a&b=2#step)", text)
        self.assertIn(f"[Jump]({row['html_url']}#save)", text)
        self.assertNotIn("javascript:", text)

    def test_warning_list_and_rejected_count(self):
        row = article()
        row["body"] += ("<table><tr><td>IMPORTANT</td></tr><tr><td><ul>"
                        "<li>Record settings</li><li>Confirm removal</li></ul></td></tr></table>")
        self.assertIn("> - Record settings\n> - Confirm removal", normalize(row).text)
        stats = {}
        with self.assertRaises(ValueError):
            main.prepare({42: row, 43: dict(row, body="")}, {42, 43}, stats)
        self.assertEqual(stats["rejected_ids"], [43])
        self.assertEqual(stats["accepted"], 1)

    def test_repeated_text_and_bad_date_rejected(self):
        for change in (dict(body="loading " * 80), dict(updated_at="yesterday")):
            with self.assertRaises(ValueError):
                normalize(article() | change)

    def test_semantics_and_identity(self):
        doc = normalize(article())
        self.assertEqual(doc.digest, normalize(article()).digest)
        self.assertNotIn("Junk", doc.text)
        for fragment in ("## Connect", "1. Open", "2. Save", "[settings](" + ORIGIN + "/guide)",
                         "device.connect()\n  save()", "![Pairing code](" + ORIGIN + "/screen)",
                         "| Public | Visible |", "> Warning:", "Article URL: " + article()["html_url"]):
            self.assertIn(fragment, doc.text)

    def test_cut_markup_and_incomplete_links(self):
        row = article()
        body = row["body"] * 6
        for broken in [body[:len(body)//5], body + "<a href=", body + "<p>unfinished",
                       body + '<a href="https://">invalid</a>', body + "<h2>bad</p>"]:
            with self.subTest(tail=broken[-12:]), self.assertRaises(ValueError):
                normalize(row | dict(body=broken))

    def test_reject_invalid_documents(self):
        for change in (dict(draft=True), dict(body="<p>Short</p>"), dict(body=""),
                       dict(id=43), dict(title="  "), dict(updated_at=None),
                       dict(html_url="https://example.org/hc/en-us/articles/42")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                normalize(article() | change)

    def test_pagination_duplicate_and_truncation(self):
        first = dict(count=30, page=1, articles=[{"id": YOUTUBE}], next_page=ENDPOINT+"?page=2")
        second = dict(count=30, page=2, articles=[{"id": i} for i in range(1, 30)], next_page=None)

        def read(*pages):
            return catalog(Mock(side_effect=[Mock(**{"json.return_value": p}) for p in pages]))

        self.assertEqual(len(read(first, second)), 30)
        for bad in (first | dict(next_page=None), first | dict(next_page="https://example.org"),
                    first | dict(articles=[{"id": 1}])):
            with self.assertRaises(ValueError):
                read(bad, second)

    @patch("sys.argv", ["main.py"])
    @patch("main.catalog", side_effect=ValueError("sensitive provider details"))
    def test_source_failure_exits_before_provider(self, _):
        with redirect_stdout(io.StringIO()) as out, patch("provider.Store") as store:
            self.assertEqual(main.run(), 1)
            store.assert_not_called()
        summary = json.loads(out.getvalue())
        self.assertEqual(summary["status"], "failed")
        self.assertEqual(summary["reason"], "source catalog failed")
        self.assertNotIn("sensitive provider details", out.getvalue())


class CitationTests(unittest.TestCase):
    def test_list_limits_and_unsupported(self):
        for marker in ["-", "*", "+", "\u2022", "1.", "2)"]:
            with self.subTest(marker=marker):
                check_citations((marker + " word\n") * 5, [])
                with self.assertRaises(ValueError):
                    check_citations((marker + " word\n") * 6, [])
        for text in ["Tomorrow will be sunny.", "It will be 24 degrees.",
                     "I cannot confirm, but it will be 24 degrees."]:
            with self.assertRaises(ValueError):
                check_response(text, [], unsupported=True)
        check_response("I do not have that information.", [], unsupported=True)

    def test_raw_citation_requires_label_and_canonical_version(self):
        doc = normalize(article())
        title = f"42-{doc.digest[:12]}.md"
        canonical = article()["html_url"]
        alias = canonical + "-" + doc.digest[:12]
        evidence = [SimpleNamespace(title=title, text="Visit https://app.optisigns.com for setup")]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "42.md"
            path.write_bytes(doc.text.encode())
            line = f"Article URL: {canonical}"
            self.assertEqual(check_response(line, evidence, 42, folder=path.parent), {42})
            for bad in [f"[Guide]({canonical})", f"Article URL: {alias}", "No sources",
                        "\n".join([line] * 4), f"See Article URL: {canonical}"]:
                with self.assertRaises(ValueError):
                    check_response(bad, evidence, 42, folder=path.parent)
            self.assertEqual(check_citations("https://app.optisigns.com", evidence, path.parent)[1], set())
            with self.assertRaises(ValueError):
                check_citations(canonical + "-fabricated", evidence, path.parent)
            path.write_bytes(b"new revision")
            with self.assertRaises(ValueError):
                check_citations(alias, evidence, path.parent)


class SyncTests(unittest.TestCase):
    def test_worker_reports_quarantine_and_preserves_local_copy(self):
        original = normalize(article() | dict(body=article()["body"] * 5))
        previous = dict(id="old", status="completed", size=len(original.text.encode()),
                        attributes={"sha256": original.digest})
        client = Mock()
        client.inventory.return_value = {42: [previous]}
        with TemporaryDirectory() as folder:
            out = Path(folder)
            saved = out / "42.md"
            saved.write_bytes(original.text.encode())
            with (patch("main.catalog", return_value={42: article()}), patch("main.YOUTUBE", 42),
                  patch("provider.Store", return_value=client), patch("main.Path", return_value=out),
                  patch("sys.argv", ["main.py"]), patch("main.load_dotenv"),
                  patch.dict("os.environ", GEMINI_API_KEY="fixture", GEMINI_FILE_SEARCH_STORE_NAME="fixture"),
                  redirect_stdout(io.StringIO()) as log):
                self.assertEqual(main.run(), 1)
            stats = json.loads(log.getvalue())
            self.assertEqual(stats["status"], "failed")
            self.assertEqual(stats["quarantine"], {"42": "severe_shrink"})
            self.assertEqual(stats["reason"], "replacement quarantined")
            self.assertEqual(saved.read_bytes(), original.text.encode())
            client.upload.assert_not_called()
            client.detach.assert_not_called()

    def setUp(self):
        self.remote = []
        self.doc = Document(1, "# Screen")
        self.changed = Document(1, "# New screen")
        self.serial = 0

    def upload(self, doc, stats):
        self.serial += 1
        stats["uploaded"] += 1
        item = dict(id=str(self.serial), status="in_progress", size=len(doc.text.encode()),
                    attributes=dict(article=str(doc.id), sha256=doc.digest, owner="q9m9"))
        self.remote.append(item)
        return item

    def sync(self, docs, failure=None):
        # Each run gets a fresh client. Only the simulated remote collection survives.
        client = Store("fixture", "fileSearchStores/test")
        client.inventory = lambda: {int(f["attributes"]["article"]): [x for x in self.remote if x["attributes"]["article"] == f["attributes"]["article"]] for f in self.remote}
        client.upload = Mock(side_effect=self.upload)
        client.wait = Mock(side_effect=lambda f: f.update(status="completed"))
        client.verify = Mock()
        client.detach = Mock(side_effect=self.remote.remove)
        if failure:
            getattr(client, failure).side_effect = RuntimeError(failure)
        stats = {}
        synchronize(client, client.inventory(), docs, stats)
        return stats

    def test_quarantine_before_upload_and_legitimate_shortening(self):
        row = article()
        original = normalize(row | dict(body=row["body"] * 5))
        shorter = normalize(row | dict(body=row["body"] * 4))
        self.sync([original])
        self.remote[0]["attributes"].update(original.structure)
        before = self.remote[0]
        with self.assertRaisesRegex(RuntimeError, "unsafe replacement"):
            self.sync([normalize(row)])
        self.assertEqual(self.remote, [before])
        self.assertEqual(self.serial, 1)
        self.assertEqual(self.sync([shorter])["updated"], 1)

    def test_structural_loss_and_legacy_metadata(self):
        from sync import replacement_risk
        old = Document(1, "## Heading\n- Instruction\n" * 10)
        self.sync([old])
        self.remote[0]["attributes"].update(old.structure)
        flat = Document(1, "Saved words without structure " * 9)
        self.assertEqual(replacement_risk(flat, self.remote), "structure_loss")
        self.remote[0].pop("size")
        self.assertEqual(replacement_risk(flat, self.remote), "missing_baseline")

    def test_unavailable_duplicate_retained_and_reported(self):
        self.sync([self.doc, Document(2, "# Missing")])
        result = self.sync([self.doc])
        self.assertEqual(result["unavailable_ids"], [2])
        self.remote.append(self.remote[-1] | dict(id="another"))
        client = Mock()
        stats = {}
        with self.assertRaisesRegex(RuntimeError, "inventory"):
            synchronize(client, {1: self.remote[:1], 2: self.remote[1:]}, [self.doc], stats)
        self.assertEqual(stats["duplicate_ids"], [2])
        self.assertEqual(stats["unresolved_ids"], [2])
        client.upload.assert_not_called()
        client.detach.assert_not_called()

    def test_chunk_estimates_distinguish_new_verified_and_unavailable(self):
        docs = [Document(n, "word " * n) for n in (300, 301, 540, 541)]
        initial = self.sync(docs)
        self.assertEqual(initial["estimated_new_chunks"], 1 + 2 + 2 + 3)
        self.assertEqual(initial["estimated_verified_chunks"], 8)
        replay = self.sync(docs[:3])
        self.assertEqual(replay["estimated_new_chunks"], 0)
        self.assertEqual(replay["estimated_verified_chunks"], 5)
        self.assertEqual(replay["active_verified"], 3)
        self.assertEqual(replay["inventory_verified"], 4)

    def test_delta_and_replay(self):
        self.assertEqual(self.sync([self.doc])["added"], 1)
        replay = self.sync([self.doc])
        self.assertEqual((replay["uploaded"], replay["skipped"]), (0, 1))
        result = self.sync([self.changed, Document(2, "# Other")])
        self.assertEqual((result["added"], result["updated"], result["detached"]), (1, 1, 1))
        self.assertEqual(len(self.remote), 2)
        self.assertEqual(self.remote[0]["attributes"]["sha256"], self.changed.digest)

    def test_interruption_and_recovery(self):
        for operation in ("upload", "wait", "verify", "detach"):
            with self.subTest(operation=operation):
                self.remote.clear()
                self.sync([self.doc])
                old = self.remote[0]
                with self.assertRaises(RuntimeError):
                    self.sync([self.changed], operation)
                self.assertIn(old, self.remote)
                retried = self.sync([self.changed])
                self.assertEqual(retried["uploaded"], int(operation == "upload"))
                self.assertEqual(len(self.remote), 1)
                self.assertNotIn(old, self.remote)

    def test_failed_index_and_duplicate(self):
        self.sync([self.doc])
        self.remote[0]["status"] = "failed"
        self.assertEqual(self.sync([self.doc])["indexed"], 1)
        self.remote.append(self.remote[0] | dict(id="extra"))
        self.assertEqual(self.sync([self.doc])["uploaded"], 0)
        self.assertEqual(len(self.remote), 1)

    def test_completed_file_still_requires_verification(self):
        self.sync([self.doc])
        with self.assertRaises(RuntimeError):
            self.sync([self.doc], "verify")

    @patch("sync.time.sleep")
    def test_silent_delete_failure_is_not_success(self, sleep):
        self.sync([self.doc])
        client = Mock()
        client.inventory.return_value = {1: list(self.remote)}
        client.upload.side_effect = self.upload
        with self.assertRaisesRegex(RuntimeError, "inventory"):
            synchronize(client, client.inventory(), [self.changed], {})
        client.detach.assert_called_once()

    def test_sdk_upload_and_recovery(self):
        from google.genai import types
        store = Store("fixture", "fileSearchStores/test")
        name = store.name + "/documents/one"
        operation = Mock(done=True, error=None)
        operation.response.document_name = name
        uploader = Mock(return_value=operation)
        store.client.file_search_stores.upload_to_file_search_store = uploader
        item = store.upload(self.doc, {"uploaded": 0})
        config = uploader.call_args.kwargs["config"]
        owner = next(m for m in config.custom_metadata if m.key == "owner")
        self.assertEqual(owner.string_value, "q9m9")
        self.assertEqual(config.mime_type, "text/markdown")
        self.assertEqual(uploader.call_args.kwargs["file"].read(), self.doc.text.encode())
        record = types.Document(name=name, state="STATE_ACTIVE", custom_metadata=config.custom_metadata)
        store.documents = Mock()
        store.documents.list.return_value = [record]
        store.documents.get.return_value = record
        self.assertEqual(store.inventory()[1][0]["id"], name)
        store.wait(item)
        store.verify(self.doc, name)
        next(m for m in record.custom_metadata if m.key == "owner").string_value = "q7m4"
        self.assertEqual(store.inventory()[1][0]["id"], name)
        store.verify(self.doc, name)
        with self.assertRaises(RuntimeError):
            store.verify(self.changed, name)
        record.state = types.DocumentState.STATE_FAILED
        with self.assertRaises(RuntimeError):
            store.wait(item)
        operation.error = {"code": 400}
        with self.assertRaises(RuntimeError):
            store.upload(self.doc, {"uploaded": 0})

    def test_unmanaged_document_rejected(self):
        store = Store("fixture", "fileSearchStores/test")
        store.documents = Mock()
        store.documents.list.return_value = [Mock(custom_metadata=[])]
        with self.assertRaises(RuntimeError):
            store.inventory()


if __name__ == "__main__":
    unittest.main()
