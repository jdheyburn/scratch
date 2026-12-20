"""Asking Plex on dee to rescan the folders new albums landed in.

Plex's API refuses requests without a token, even from dee itself. The token
is in Plex's settings file, readable only by the `plex` user, so the program
below runs on dee, reads it with passwordless sudo, and uses it in a header.
It never prints the token or puts it in anyone's argv. The program goes in
`python3 -c` so stdin stays free for the folder paths.

beets reports paths under `/mnt/nfs/Backup/...`; `Backup` is a symlink to `.`,
and Plex knows the same folders as `/mnt/nfs/media/music/...`. A path Plex
doesn't recognise rescans nothing and still answers 200, so paths are
rewritten before they're sent.
"""

from __future__ import annotations

import shlex
from collections.abc import Callable, Sequence

from musictrack.sources.dee import run_with_input
from musictrack.sources.plex import DATABASE, DELIMITER, MUSIC_ROOT

BEETS_ROOT = "/mnt/nfs/Backup/media/music"
PREFERENCES = "/var/lib/plex/Plex Media Server/Preferences.xml"

PROGRAM = """\
import pathlib, sqlite3, subprocess, sys, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as tree
read = subprocess.run({read_cmd!r} + [{preferences!r}], capture_output=True)
if read.returncode != 0:
    sys.exit("could not read Plex's settings")
token = tree.fromstring(read.stdout).get("PlexOnlineToken")
if not token:
    sys.exit("Plex's settings hold no token")
uri = pathlib.Path({database!r}).as_uri() + "?mode=ro"
row = sqlite3.connect(uri, uri=True).execute(
    "select s.id from library_sections s"
    " join section_locations l on l.library_section_id = s.id"
    " where s.section_type = 8 and l.root_path = ?",
    ({root!r},),
).fetchone()
if row is None:
    sys.exit("no Plex music section at " + {root!r})
for path in filter(None, (line.rstrip("\\n") for line in sys.stdin)):
    url = {base!r} + f"/library/sections/{{row[0]}}/refresh?path=" + urllib.parse.quote(path)
    request = urllib.request.Request(url, headers={{"X-Plex-Token": token}})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            status = response.status
    except urllib.error.HTTPError as problem:
        status = problem.code
    except OSError:
        status = 0
    if 200 <= status < 300:
        print("ok" + {delimiter!r} + path)
    else:
        print("fail" + {delimiter!r} + path + {delimiter!r} + str(status))
"""


def plex_path(beets_path: str) -> str:
    """The same folder, as Plex knows it."""
    if beets_path == BEETS_ROOT or beets_path.startswith(BEETS_ROOT + "/"):
        return MUSIC_ROOT + beets_path[len(BEETS_ROOT) :]
    return beets_path


def rescan_script(
    preferences: str = PREFERENCES,
    database: str = DATABASE,
    base: str = "http://127.0.0.1:32400",
    read_cmd: Sequence[str] = ("sudo", "-n", "cat"),
) -> str:
    """The shell command for dee. Folder paths arrive on stdin, one per line."""
    program = PROGRAM.format(
        read_cmd=list(read_cmd),
        preferences=preferences,
        database=database,
        root=MUSIC_ROOT,
        base=base,
        delimiter=DELIMITER,
    )
    return f"python3 -c {shlex.quote(program)}"


def rescan(
    album_dirs: Sequence[str],
    run: Callable[[str, str], str] = run_with_input,
) -> list[str]:
    """Ask Plex to rescan each album folder. Returns the paths it accepted."""
    if not album_dirs:
        return []
    stdin = "".join(plex_path(folder) + "\n" for folder in album_dirs)
    accepted = []
    for line in run(rescan_script(), stdin).splitlines():
        parts = line.split(DELIMITER)
        if len(parts) == 2 and parts[0] == "ok":
            accepted.append(parts[1])
    return accepted
