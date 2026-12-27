"""Tests for download.py. They use a small local server, not the internet.

    python3 -m unittest
"""
import contextlib
import hashlib
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import download

ZIM_OLD, ZIM_NEW, MAP = b"old" * 1000, bytes(range(256)) * 9000, b"map" * 5000


class Site(BaseHTTPRequestHandler):
    files, cut_once, ranges = {}, set(), []

    def do_GET(self):
        path = self.path.split("?")[0]
        body = self.files.get(path)
        if body is None:
            return self.send_error(404)
        start = 0
        if wanted := self.headers.get("Range"):
            start = int(wanted.removeprefix("bytes=").rstrip("-"))
            self.ranges.append(start)
        if start and start >= len(body):
            return self.send_error(416)
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(body) - start))
        self.send_header("Last-Modified", "Sat, 26 Dec 2026 21:00:00 GMT")
        self.end_headers()
        end = len(body)
        if path in self.cut_once:  # drop the connection half way, one time
            self.cut_once.discard(path)
            end = len(body) // 2
        self.wfile.write(body[start:end])

    def log_message(self, *_):
        pass


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        root = f"http://127.0.0.1:{self.server.server_port}"

        def entry(name):
            return (f'<entry><link rel="http://opds-spec.org/acquisition/open-access" '
                    f'type="application/x-zim" href="{root}/{name}.meta4" length="1" /></entry>')

        names = ["wikipedia_sq_all_maxi_2026-01.zim", "wikipedia_sq_all_maxi_2026-10.zim",
                 "wikipedia_sq_all_mini_2026-11.zim"]
        feed = '<feed xmlns="http://www.w3.org/2005/Atom">' + "".join(map(entry, names)) + "</feed>"
        index = {"features": [{"properties": {"id": "albania", "urls": {"pbf": f"{root}/albania-latest.osm.pbf"}}}]}
        self.zim, self.map = "/" + names[1], "/albania-latest.osm.pbf"
        Site.files = {
            "/catalogue": feed.encode(), "/index": json.dumps(index).encode(),
            "/" + names[0]: ZIM_OLD, self.zim: ZIM_NEW, self.map: MAP,
            self.zim + ".sha256": f"{hashlib.sha256(ZIM_NEW).hexdigest()}  {names[1]}\n".encode(),
            self.map + ".md5": f"{hashlib.md5(MAP).hexdigest()}  albania-latest.osm.pbf\n".encode(),
        }
        Site.cut_once, Site.ranges = set(), []
        download.KIWIX_CATALOGUE, download.GEOFABRIK_INDEX = root + "/catalogue", root + "/index"
        download._geofabrik, download.RETRY_WAIT, download.CHUNK = None, 0, 65536
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.zim_file = self.folder / "library" / names[1]

    def run_command(self, *arguments):
        self.output = io.StringIO()
        with contextlib.redirect_stdout(self.output), contextlib.redirect_stderr(self.output):
            where = [] if arguments[0] == "check" else ["--to", str(self.folder)]
            return download.main([*arguments, *where])

    def test_gets_newest_edition_and_records_it(self):
        self.assertEqual(self.run_command("get", "wikipedia-sq", "map-albania"), 0)
        self.assertEqual(self.zim_file.read_bytes(), ZIM_NEW)
        manifest = json.loads((self.folder / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["wikipedia-sq"]["edition"], "2026-10")
        self.assertEqual(manifest["map-albania"]["edition"], "2026-12-26")
        self.assertIn("OpenStreetMap contributors", (self.folder / "CREDITS.txt").read_text(encoding="utf-8"))
        self.assertEqual(list(self.folder.rglob("*.part*")), [])

    def test_continues_after_a_dropped_connection(self):
        Site.cut_once = {self.zim}
        self.assertEqual(self.run_command("get", "wikipedia-sq"), 0)
        self.assertEqual(self.zim_file.read_bytes(), ZIM_NEW)
        self.assertTrue(Site.ranges and Site.ranges[0] > 0)

    def test_does_not_mix_two_editions(self):
        self.zim_file.parent.mkdir()
        self.zim_file.with_name(self.zim_file.name + ".part").write_bytes(b"part of another edition")
        self.zim_file.with_name(self.zim_file.name + ".part.txt").write_text("0" * 64)
        self.assertEqual(self.run_command("get", "wikipedia-sq"), 0)
        self.assertEqual(self.zim_file.read_bytes(), ZIM_NEW)
        self.assertEqual(Site.ranges, [])

    def test_rejects_a_damaged_download(self):
        Site.files[self.zim] = ZIM_NEW[:-1] + b"x"
        self.assertEqual(self.run_command("get", "wikipedia-sq"), 1)
        self.assertFalse(self.zim_file.exists())

    def test_refuses_a_file_without_a_checksum(self):
        del Site.files[self.zim + ".sha256"]
        self.assertEqual(self.run_command("get", "wikipedia-sq"), 1)
        self.assertFalse(self.zim_file.exists())

    def test_uses_the_meta4_checksum_as_a_backup(self):
        del Site.files[self.zim + ".sha256"]
        digest = hashlib.sha256(ZIM_NEW).hexdigest()
        Site.files[self.zim + ".meta4"] = f'<hash type="sha-256">{digest}</hash>'.encode()
        self.assertEqual(self.run_command("get", "wikipedia-sq"), 0)

    def test_second_run_downloads_nothing(self):
        self.run_command("get", "wikipedia-sq")
        self.assertEqual(self.run_command("get", "wikipedia-sq"), 0)
        self.assertIn("already have", self.output.getvalue())

    def test_verify_finds_damage(self):
        self.run_command("get", "map-albania")
        self.assertEqual(self.run_command("verify"), 0)
        next((self.folder / "maps").iterdir()).write_bytes(b"broken")
        self.assertEqual(self.run_command("verify"), 1)
        self.assertIn("DAMAGED", self.output.getvalue())

    def test_check_reports_items_that_are_missing(self):
        self.assertEqual(self.run_command("check"), 1)  # this server has only two of them
        self.assertIn("good     albania-latest.osm.pbf", self.output.getvalue())
        self.assertIn("PROBLEM  map-kosovo", self.output.getvalue())

    def test_planned_items_cannot_be_downloaded(self):
        self.assertEqual(self.run_command("get", "start-here"), 1)


class ContentTests(unittest.TestCase):
    def test_every_ready_item_has_source_licence_and_credit(self):
        for item in download.load_items():
            for field in ("source", "source_url", "licence", "licence_url", "credit", "fetch"):
                if item["status"] == "ready":
                    self.assertTrue(item.get(field), f"{item['id']} has no {field}")

    def test_content_md_is_up_to_date(self):
        saved = (download.HERE / "CONTENT.md").read_text(encoding="utf-8")
        self.assertEqual(saved, download.register(download.load_items()))


if __name__ == "__main__":
    unittest.main()
