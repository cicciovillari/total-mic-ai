#!/usr/bin/env python3
"""Download the impostor voices listed in impostors.yaml (public MLS clips, CC BY 4.0).

The archives are streamed: only the members listed in the manifest are read, then the
connection is closed. Every file is verified with sha256 before it is written.
Already present files with the right hash are skipped, so the script is idempotent.
"""
import argparse
import hashlib
import sys
import tarfile
import urllib.request
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def fetch_archive(url, wanted, timeout):
    """Return {name: bytes} for the members in 'wanted', reading the tar.gz as a stream."""
    found = {}
    req = urllib.request.Request(url, headers={"User-Agent": "mic-ai-fetch-impostors"})
    with urllib.request.urlopen(req, timeout=timeout) as r, tarfile.open(fileobj=r, mode="r|gz") as t:
        for m in t:
            name = Path(m.name).name
            if m.isfile() and name in wanted:
                found[name] = t.extractfile(m).read()
                if len(found) == len(wanted):
                    break
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", default=str(HERE / "impostors.yaml"))
    ap.add_argument("--dest", default=None, help="output folder (default: 'dest' in the manifest)")
    a = ap.parse_args()
    man = yaml.safe_load(Path(a.manifest).read_text())
    dest = Path(a.dest or man["dest"]).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    base = f"{man['base_url']}/{man['revision']}/{man['subdir']}"
    ok = bad = 0
    for arc in man["archives"]:
        todo = {}
        for i, f in enumerate(arc["files"], 1):
            out = dest / f"{arc['speaker']}_{i}{Path(f['name']).suffix}"
            if out.exists() and sha256(out.read_bytes()) == f["sha256"]:
                ok += 1
                continue
            todo[f["name"]] = (out, f["sha256"])
        if not todo:
            continue
        url = f"{base}/{arc['archive']}"
        print(f"speaker {arc['speaker']}: {len(todo)} clip(s) from {arc['archive']}", flush=True)
        try:
            got = fetch_archive(url, set(todo), man["timeout_s"])
        except Exception as e:   # network or archive error: report and continue
            print(f"  error: {e}", file=sys.stderr)
            bad += len(todo)
            continue
        for name, (out, want) in todo.items():
            data = got.get(name)
            if data is None or sha256(data) != want:
                print(f"  {name}: missing or wrong sha256, skipped", file=sys.stderr)
                bad += 1
                continue
            tmp = out.with_suffix(out.suffix + ".part")
            tmp.write_bytes(data)
            tmp.replace(out)
            ok += 1
    print(f"impostor clips in {dest}: {ok} ok, {bad} failed")
    print(f"source: {man['dataset']} ({man['license']})")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
