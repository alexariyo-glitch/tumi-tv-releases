"""Builds guide.json.gz for the app: programme titles and times for the channels in the two playlists.

    python build.py guide.json.gz           build
    python build.py guide.json.gz --off     publish an empty guide, which switches the guide off in the app

Uses only the Python standard library. Runs daily from guide.yml in the public releases repository.
"""
import collections
import gzip
import io
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime

PLAYLISTS = ["https://iptv-org.github.io/iptv/languages/%s.m3u" % code for code in ("eng", "spa")]
INDEX = "https://iptv-org.github.io/api/guides.json"
SOURCE = "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/%s.xml"
QUALITY = {"SD", "HD", "FHD", "UHD", "4K"}  # must match Catalog.keyOf in the app
HOURS = 48
MINIMUM_CHANNELS = 200  # fewer than this means a source broke: keep yesterday's file


def fetch(address, attempts=5):
    """A busy server is asked again after a pause. A missing file (404) is not."""
    for attempt in range(1, attempts + 1):
        try:
            return download(address)
        except OSError as error:
            if getattr(error, "code", None) == 404 or attempt == attempts:
                raise
            time.sleep(10 * attempt)


def download(address):
    request = urllib.request.Request(address, headers={"Accept-Encoding": "gzip", "User-Agent": "guide-builder"})
    with urllib.request.urlopen(request, timeout=90) as response:
        body = response.read()
        return gzip.decompress(body) if response.headers.get("Content-Encoding") == "gzip" else body


def key(channel, feed):
    return channel if not feed or feed in QUALITY else channel + "@" + feed


def seconds(stamp):
    return int(datetime.strptime(stamp, "%Y%m%d%H%M%S %z").timestamp())


def playlist_keys():
    keys = set()
    for address in PLAYLISTS:
        for tvg in re.findall(r'tvg-id="([^"]+)"', fetch(address).decode("utf-8")):
            channel, _, feed = tvg.partition("@")
            keys.add(key(channel, feed))
    return keys


def build():
    mine = playlist_keys()
    wanted = collections.defaultdict(lambda: collections.defaultdict(set))  # file -> source id -> app keys
    for entry in json.loads(fetch(INDEX)):
        if entry["site"] == "i.mjh.nz" and entry["channel"] and key(entry["channel"], entry["feed"]) in mine:
            path, source_id = entry["site_id"].split("#", 1)
            wanted[path][source_id].add(key(entry["channel"], entry["feed"]))

    now = int(time.time())
    end = now + HOURS * 3600
    channels = {}
    for path, ids in sorted(wanted.items()):
        try:
            document = fetch(SOURCE % path)
        except OSError as error:
            # a file the source has dropped is skipped; anything else would publish a thinner guide
            if getattr(error, "code", None) != 404:
                sys.exit("could not read %s: %s; keeping the published guide" % (path, error))
            print("skipped", path, error, file=sys.stderr)
            continue
        found = collections.defaultdict(set)
        for _, element in ET.iterparse(io.BytesIO(document)):
            if element.tag != "programme":
                continue
            source_id = element.get("channel")
            if source_id in ids:
                start, stop = seconds(element.get("start")), seconds(element.get("stop"))
                if stop > now and start < end and stop > start:
                    found[source_id].add((start, stop, (element.findtext("title") or "").strip()))
            element.clear()
        for source_id, programmes in found.items():
            for app_key in ids[source_id]:
                if len(programmes) > len(channels.get(app_key, [])):
                    channels[app_key] = sorted(programmes)
    return channels


def main():
    target = sys.argv[1]
    off = "--off" in sys.argv[2:]
    channels = {} if off else build()
    if not off and len(channels) < MINIMUM_CHANNELS:
        sys.exit("only %d channels have data; not publishing" % len(channels))
    data = {"version": 1, "enabled": not off, "generated": int(time.time()), "channels": channels}
    with gzip.open(target, "wt", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, separators=(",", ":"))
    print("channels", len(channels), "programmes", sum(map(len, channels.values())))


if __name__ == "__main__":
    main()
