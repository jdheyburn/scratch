"""Asking Plex on dee to rescan new album folders.

The token lives in a file only the `plex` user can read. The rescan program
reads it on dee, uses it in a header, and never prints it. Here the program
runs for real against a fixture settings file, a fixture database and a local
HTTP server standing in for Plex.
"""

import http.server
import shlex
import sqlite3
import subprocess
import threading
import urllib.parse

import pytest

from musictrack.sources.plex import MUSIC_ROOT
from musictrack.sources.plex_rescan import plex_path, rescan, rescan_script

TOKEN = "TOKEN123"


@pytest.mark.parametrize(
    ("beets", "plex"),
    [
        ("/mnt/nfs/Backup/media/music/A/B", "/mnt/nfs/media/music/A/B"),
        ("/mnt/nfs/media/music/A/B", "/mnt/nfs/media/music/A/B"),
    ],
)
def test_plex_path(beets, plex):
    assert plex_path(beets) == plex


def test_rescan_sends_rewritten_paths_on_stdin():
    calls = []

    def run(script, stdin):
        calls.append((script, stdin))
        return "ok@@/mnt/nfs/media/music/A/B\n"

    assert rescan(["/mnt/nfs/Backup/media/music/A/B"], run) == ["/mnt/nfs/media/music/A/B"]
    [(_, stdin)] = calls
    assert stdin == "/mnt/nfs/media/music/A/B\n"


def test_rescan_reports_failures():
    def run(script, stdin):
        return "ok@@/mnt/nfs/media/music/A\nfail@@/mnt/nfs/media/music/B@@404\n"

    found = rescan(["/mnt/nfs/media/music/A", "/mnt/nfs/media/music/B"], run)
    assert found == ["/mnt/nfs/media/music/A"]


def test_rescan_of_nothing_asks_nothing():
    def run(script, stdin):
        raise AssertionError("no paths, no ssh")

    assert rescan([], run) == []


@pytest.fixture
def fake_plex(tmp_path):
    preferences = tmp_path / "Preferences.xml"
    preferences.write_text(f'<?xml version="1.0"?><Preferences PlexOnlineToken="{TOKEN}"/>')
    database = tmp_path / "library.db"
    db = sqlite3.connect(database)
    db.execute("create table library_sections (id integer, section_type integer)")
    db.execute("create table section_locations (library_section_id integer, root_path text)")
    db.executemany("insert into library_sections values (?, ?)", [(1, 8), (2, 1)])
    db.executemany(
        "insert into section_locations values (?, ?)",
        [(1, MUSIC_ROOT), (2, "/mnt/nfs/media/film")],
    )
    db.commit()
    db.close()
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("X-Plex-Token")))
            missing = "missing" in urllib.parse.unquote(self.path)
            self.send_response(404 if missing else 200)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield preferences, database, f"http://127.0.0.1:{server.server_port}", seen
    server.shutdown()


def test_token_never_printed_or_in_argv(fake_plex):
    preferences, database, base, seen = fake_plex
    live = shlex.split(rescan_script())
    assert live[:2] == ["python3", "-c"]
    program = live[2]
    assert "print(token" not in program
    assert program.count("subprocess.run(") == 1 and "['sudo', '-n', 'cat']" in program
    script = rescan_script(str(preferences), str(database), base, ("cat",))
    result = subprocess.run(
        ["sh", "-c", script],
        input="/mnt/nfs/media/music/A/B\n/mnt/nfs/media/music/missing\n",
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert TOKEN not in result.stdout + result.stderr
    assert TOKEN not in script
    assert result.stdout.splitlines() == [
        "ok@@/mnt/nfs/media/music/A/B",
        "fail@@/mnt/nfs/media/music/missing@@404",
    ]
    assert seen[0] == (
        "/library/sections/1/refresh?path=" + urllib.parse.quote("/mnt/nfs/media/music/A/B"),
        TOKEN,
    )


def test_unreadable_settings_exit_without_the_token(fake_plex, tmp_path):
    _, database, base, _ = fake_plex
    script = rescan_script(str(tmp_path / "nope.xml"), str(database), base, ("cat",))
    result = subprocess.run(["sh", "-c", script], input="", capture_output=True, text=True)
    assert result.returncode != 0
    assert "Plex" in result.stderr and TOKEN not in result.stderr
