#!/usr/bin/env python3
"""Compare both reviewed inventories to the public cache before uploading anything."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import urllib.error
import urllib.request

from prepare_release import CACHE, DIST, KEY, SYSTEMS, require, verify_signed_fields


def fetch(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'Centaur-release-check/1'})
    with urllib.request.urlopen(request, timeout=45) as response:
        return response.read()


def check_public_paths(work):
    identity = json.loads(fetch('https://app.cachix.org/api/v1/cache/mattatgit-centaur'))
    require(identity['isPublic'] is True and identity['uri'].rstrip('/') == CACHE and
            KEY in identity['publicSigningKeys'], 'Public destination identity differs')
    release = json.loads((work/'assets'/('centaur-' + DIST + '.json')).read_bytes())
    result = {}
    for system in SYSTEMS:
        inventory = release['packages'][system]['paths']

        def compare(path):
            filename = Path(path).name.split('-', 1)[0] + '.narinfo'
            try:
                raw = fetch(CACHE + '/' + filename)
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise
                pilot = (work/system/'cache'/filename).read_text()
                compressed = [int(s[10:]) for s in pilot.splitlines() if s.startswith('FileSize: ')]
                require(len(compressed) == 1, 'Missing pilot transfer size for ' + path)
                return path, compressed[0]
            with tempfile.TemporaryDirectory() as temp:
                verify_signed_fields(raw, path, inventory[path], KEY, Path(temp))
            return path, None

        with ThreadPoolExecutor(max_workers=8) as pool:
            checked = dict(pool.map(compare, inventory))
        missing = {path: size for path, size in checked.items() if size is not None}
        result[system] = dict(verifiedExisting=len(checked)-len(missing), missing=missing,
                              missingPilotCompressedBytes=sum(missing.values()))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('verified_work_directory', type=Path)
    print(json.dumps(check_public_paths(parser.parse_args().verified_work_directory), sort_keys=True, indent=2))
