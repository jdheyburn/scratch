"""The shell that downloads and unzips on dee, run here under real zsh and bash.

dee's login shell is zsh, where a glob matching nothing is an error and names
full of quotes and dollars are where quoting goes wrong. curl reads `file://`
URLs, so the download itself runs for real against a local zip.
"""

import os
import shutil
import subprocess
import zipfile

import pytest
from musiclib.errors import RemoteError

from musictrack.errors import DownloadError
from musictrack.sources.bandcamp_dee import (
    curl_config,
    delete_script,
    destination,
    download,
    download_script,
    pending,
    track_script,
)
from musictrack.sources.bandcamp_download import Download

SHELLS = [s for s in ("zsh", "bash") if shutil.which(s)]

pytestmark = pytest.mark.skipif(
    not SHELLS or not shutil.which("curl") or not shutil.which("unzip"),
    reason="needs a shell, curl and unzip",
)


def run_local(shell):
    """A runner that does what ssh would, minus the ssh."""

    def run(script, stdin=None):
        result = subprocess.run([shell, "-c", script], input=stdin, capture_output=True, text=True)
        if result.returncode != 0:
            raise RemoteError(result.stderr.strip() or f"exit {result.returncode}")
        return result.stdout

    return run


@pytest.fixture(params=SHELLS)
def shell(request):
    return request.param


@pytest.fixture
def pending_dir(tmp_path):
    d = tmp_path / "pending"
    d.mkdir()
    return d


@pytest.fixture
def make_zip(tmp_path):
    def build(members=("01 Track.flac", "cover.jpg"), raw=None):
        path = tmp_path / "album.zip"
        if raw is not None:
            path.write_bytes(raw)
        else:
            with zipfile.ZipFile(path, "w") as archive:
                for name in members:
                    archive.writestr(name, b"bytes")
        return path

    return build


@pytest.fixture
def make_flac(tmp_path):
    def build(raw=b"fLaC" + b"\0" * 8):
        path = tmp_path / "track.flac"
        path.write_bytes(raw)
        return path

    return build


def item(url, artist="Barker", album="Utility", ref="4104692156", track=False):
    return Download(ref, artist, album, "1MB", url, track)


def tune(url):
    return item(url, artist="Bok Bok", album="It's $5", ref="2", track=True)


def test_download_unzips_and_removes_zip(shell, pending_dir, make_zip):
    url = make_zip().as_uri()
    dest = download(item(url), run_local(shell), str(pending_dir))
    assert dest == "Barker - Utility (4104692156)"
    assert (pending_dir / dest / "01 Track.flac").is_file()
    assert sorted(p.name for p in pending_dir.iterdir()) == [dest]


def test_html_instead_of_zip_fails_and_leaves_nothing(pending_dir, make_zip):
    url = make_zip(raw=b"<html>expired</html>").as_uri()
    with pytest.raises(DownloadError, match="not a zip"):
        download(item(url), run_local("zsh"), str(pending_dir))
    assert list(pending_dir.iterdir()) == []


def test_zip_without_flac_fails(pending_dir, make_zip):
    url = make_zip(members=("cover.jpg",)).as_uri()
    with pytest.raises(DownloadError, match="no FLAC in the zip"):
        download(item(url), run_local("zsh"), str(pending_dir))
    assert list(pending_dir.iterdir()) == []


def test_track_download_keeps_the_flac_and_marks_it(shell, pending_dir, make_flac):
    dest = download(tune(make_flac().as_uri()), run_local(shell), str(pending_dir))
    assert dest == "Bok Bok - It's $5 (2)"
    assert {p.name for p in (pending_dir / dest).iterdir()} == {f"{dest}.flac", ".singleton"}
    assert [p.name for p in pending_dir.iterdir()] == [dest]


def test_html_instead_of_flac_fails_and_leaves_nothing(pending_dir, make_flac):
    url = make_flac(raw=b"<html>expired</html>").as_uri()
    with pytest.raises(DownloadError, match="not a FLAC"):
        download(tune(url), run_local("zsh"), str(pending_dir))
    assert list(pending_dir.iterdir()) == []


def test_a_killed_track_download_leaves_no_folder(pending_dir, tmp_path):
    """A dropped ssh session or a reboot kills the shell before its trap runs.
    Nothing may look like a download waiting to import."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text(
        '#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = -o ] && out=$2; shift; done\n'
        'printf fLaC > "$out"\nkill -KILL $PPID\n'
    )
    (bin_dir / "curl").chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    script = track_script("Bok Bok - It's $5 (2)", str(pending_dir))
    subprocess.run(["zsh", "-c", script], input="", env=env, capture_output=True, text=True)
    assert pending(run_local("zsh"), str(pending_dir)) == []


def test_a_track_download_is_listed_as_waiting(shell, pending_dir, make_flac):
    download(tune(make_flac().as_uri()), run_local(shell), str(pending_dir))
    assert pending(run_local(shell), str(pending_dir)) == [("Bok Bok - It's $5 (2)", 1)]


def test_url_never_in_script():
    assert "sig=SIG" not in download_script("Barker - Utility (1)")
    assert "sig=SIG" not in track_script("Barker - Utility (1)")


@pytest.mark.parametrize(
    ("url", "config"),
    [
        ("https://x/?a=1&sig=SIG", 'url = "https://x/?a=1&sig=SIG"\n'),
        ('https://x/"q\\', 'url = "https://x/\\"q\\\\"\n'),
    ],
)
def test_curl_config_escapes(url, config):
    assert curl_config(url) == config


@pytest.mark.parametrize(
    ("artist", "album", "folder"),
    [
        ("It's", '"Live"', 'It\'s - "Live" (1)'),
        ("$HOME", "x", "$HOME - x (1)"),
        ("`x`", "y", "`x` - y (1)"),
        ("A/B", "C\\D", "A_B - C_D (1)"),
        ("Café", "(Remix)", "Café - (Remix) (1)"),
    ],
)
def test_destination_survives_zsh(artist, album, folder, pending_dir, make_zip):
    assert destination(artist, album, "1") == folder
    download(item(make_zip().as_uri(), artist, album, "1"), run_local("zsh"), str(pending_dir))
    assert [p.name for p in pending_dir.iterdir()] == [folder]


def test_pending_listing_empty_and_missing(pending_dir, tmp_path):
    run = run_local("zsh")
    assert pending(run, str(pending_dir)) == []
    assert pending(run, str(tmp_path / "missing")) == []


def test_pending_lists_folders_with_counts(shell, pending_dir):
    (pending_dir / "a (1)").mkdir()
    (pending_dir / "a (1)" / "1.flac").write_bytes(b"")
    (pending_dir / "a (1)" / "2.flac").write_bytes(b"")
    (pending_dir / "b (2)").mkdir()
    (pending_dir / ".hidden").mkdir()
    assert pending(run_local(shell), str(pending_dir)) == [("a (1)", 2), ("b (2)", 0)]


def test_delete_script_removes_only_named_folders(pending_dir):
    for name in ("keep (1)", "go (2)", "It's (3)"):
        (pending_dir / name).mkdir()
    run_local("zsh")(delete_script(["go (2)", "It's (3)"], str(pending_dir)))
    assert [p.name for p in pending_dir.iterdir()] == ["keep (1)"]


@pytest.mark.parametrize("dest", ["", ".", "..", "a/b"])
def test_delete_script_refuses(dest):
    with pytest.raises(ValueError):
        delete_script([dest])
