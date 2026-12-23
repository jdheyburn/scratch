"""Bandcamp downloads on dee: fetch an album's zip or a track's FLAC, list
what's waiting, delete.

Every snippet runs in dee's login shell, zsh, so none uses a bare glob (an
error there when nothing matches) and every path is quoted. The signed URL
reaches curl as config on stdin (`-K -`), never as an argument.
"""

from __future__ import annotations

import shlex
from collections.abc import Callable, Sequence

from musiclib.errors import RemoteError
from musiclib.remote import run_remote

from musictrack.errors import DownloadError
from musictrack.sources.bandcamp_download import Download
from musictrack.sources.dee import run_streaming

PENDING = "/mnt/nfs/media/pending/bandcamp"
MARKER = ".import-started"
# A track purchase's folder holds this, so the import knows it's a singleton.
SINGLETON = ".singleton"


def destination(artist: str, album: str, ref: str) -> str:
    """The folder name, unique by item id. Separators are replaced the way
    beets and musiclib replace them."""
    name = f"{artist} - {album} ({ref})"
    return name.replace("/", "_").replace("\\", "_").strip()


def curl_config(url: str) -> str:
    """The URL as a curl config line, which curl reads from stdin."""
    escaped = url.replace("\\", "\\\\").replace('"', '\\"')
    return f'url = "{escaped}"\n'


def download_script(dest: str, directory: str = PENDING) -> str:
    """Fetch into `<dest>.zip.part`, check it's a zip, unzip into `<dest>`.

    Any failure removes both, so a half-download never looks like an album.
    """
    return "\n".join(
        [
            "set -e",
            f"mkdir -p {shlex.quote(directory)}",
            f"cd {shlex.quote(directory)}",
            f"dest={shlex.quote(dest)}",
            'rm -rf -- "$dest" "$dest.zip.part"',
            'trap \'st=$?; [ $st -eq 0 ] || rm -rf -- "$dest" "$dest.zip.part"\' EXIT',
            'curl -fL --retry 3 --progress-bar -o "$dest.zip.part" -K -',
            '[ "$(head -c 2 "$dest.zip.part")" = PK ] || { echo "not a zip" >&2; exit 1; }',
            'unzip -q "$dest.zip.part" -d "$dest"',
            '[ -n "$(find "$dest" -type f -name \'*.flac\' | head -n 1)" ]'
            ' || { echo "no FLAC in the zip" >&2; exit 1; }',
            'rm -f -- "$dest.zip.part"',
        ]
    )


def track_script(dest: str, directory: str = PENDING) -> str:
    """Fetch a track's bare FLAC beside the folder, then make the folder, mark
    it as a singleton and move the FLAC in. A kill the trap never sees leaves
    a stray `.part` file, never a folder that looks like a download."""
    return "\n".join(
        [
            "set -e",
            f"mkdir -p {shlex.quote(directory)}",
            f"cd {shlex.quote(directory)}",
            f"dest={shlex.quote(dest)}",
            'rm -rf -- "$dest" "$dest.flac.part"',
            'trap \'st=$?; [ $st -eq 0 ] || rm -rf -- "$dest" "$dest.flac.part"\' EXIT',
            'curl -fL --retry 3 --progress-bar -o "$dest.flac.part" -K -',
            '[ "$(head -c 4 "$dest.flac.part")" = fLaC ] || { echo "not a FLAC" >&2; exit 1; }',
            'mkdir -- "$dest"',
            f': > "$dest/{SINGLETON}"',
            'mv -- "$dest.flac.part" "$dest/$dest.flac"',
        ]
    )


def download(
    item: Download,
    run: Callable[[str, str], object] = run_streaming,
    directory: str = PENDING,
) -> str:
    """Download one purchase on dee, returning its folder name."""
    dest = destination(item.artist, item.album, item.ref)
    script = track_script if item.track else download_script
    try:
        run(script(dest, directory), curl_config(item.url))
    except RemoteError as problem:
        raise DownloadError(str(problem)) from None
    return dest


def pending_listing_script(directory: str = PENDING) -> str:
    """One `name|flac_count` line per folder waiting in `directory`."""
    return (
        f"cd {shlex.quote(directory)} 2>/dev/null || exit 0;"
        ' find . -mindepth 1 -maxdepth 1 -type d ! -name ".*" | sort |'
        ' while IFS= read -r d; do d="${d#./}";'
        ' n=$(find "$d" -type f -name "*.flac" | wc -l | tr -d " ");'
        ' echo "$d|$n"; done'
    )


def pending(
    run: Callable[[str], str] = run_remote, directory: str = PENDING
) -> list[tuple[str, int]]:
    """Downloaded albums still waiting, with how many FLACs each holds."""
    found = []
    for line in filter(None, run(pending_listing_script(directory)).splitlines()):
        # Album names can hold `|`; the count is always last.
        name, count = line.rsplit("|", 1)
        found.append((name, int(count)))
    return found


def delete_script(dests: Sequence[str], directory: str = PENDING) -> str:
    """Remove imported albums' folders, and nothing outside `directory`."""
    for dest in dests:
        if dest in ("", ".", "..") or "/" in dest:
            raise ValueError(f"refusing to delete {dest!r}")
    names = " ".join(shlex.quote(dest) for dest in dests)
    return f"cd {shlex.quote(directory)} && rm -rf -- {names}"
