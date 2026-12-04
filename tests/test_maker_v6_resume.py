import importlib.util
import hashlib
import json
import os
from pathlib import Path


SCRIPT_PATH = Path(__file__).parents[1] / "maker-v6.py"
SPEC = importlib.util.spec_from_file_location("maker_v6", SCRIPT_PATH)
maker_v6 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(maker_v6)


def test_hash_local_file_verifies_huggingface_digest(tmp_path):
    content = b"abcdefgh"
    local_path = tmp_path / "model.bin"
    local_path.write_bytes(content)
    file_entry = maker_v6.MBFile(
        "model.bin",
        len(content),
        lfs_sha256=hashlib.sha256(content).hexdigest(),
        commit_sha="a" * 40,
    )

    pieces, error = maker_v6._hash_local_file(
        local_path, file_entry, pad_size=0, piece_length=4, chunk_size=3
    )

    assert error is None
    assert pieces == hashlib.sha1(b"abcd").digest() + hashlib.sha1(b"efgh").digest()

    file_entry.lfs_sha256 = "0" * 64
    pieces, error = maker_v6._hash_local_file(
        local_path, file_entry, pad_size=0, piece_length=4, chunk_size=3
    )
    assert pieces is None
    assert "does not match" in error


def test_run_go_hasher_calculates_an_existing_download_without_network(tmp_path):
    content = b"abcdefgh"
    commit = "a" * 40
    file_entry = maker_v6.MBFile(
        "model.bin",
        len(content),
        lfs_sha256=hashlib.sha256(content).hexdigest(),
        commit_sha=commit,
    )
    write_dir = tmp_path / "seeds"
    output_path = write_dir / "repo" / "resolve" / commit / "model.bin"
    output_path.parent.mkdir(parents=True)
    output_path.write_bytes(content)
    pads = maker_v6._bep5_padding_sizes([file_entry], 4)

    pieces, error = maker_v6.run_go_hasher(
        [file_entry], pads, 4, str(tmp_path / "missing-hasher"), 1, 3, 1,
        None, "https://example.invalid", "org", "repo",
        write_dir=write_dir, cache_dir=tmp_path / "cache",
    )

    assert error is None
    assert pieces == hashlib.sha1(b"abcd").digest() + hashlib.sha1(b"efgh").digest()


def test_run_go_hasher_reuses_per_file_piece_cache(tmp_path):
    hasher = tmp_path / "fake-hasher.py"
    calls_path = tmp_path / "calls.jsonl"
    hasher.write_text(
        """#!/usr/bin/env python3
import json
import os
import sys

spec = json.load(sys.stdin)
with open(os.environ["FAKE_HASHER_CALLS"], "a", encoding="utf-8") as calls:
    calls.write(json.dumps(spec) + "\\n")
output = bytearray()
for file in spec["files"]:
    count = (file["size"] + file["pad_size"] + spec["piece_length"] - 1) // spec["piece_length"]
    pieces = bytes([65 + file["index"]]) * (20 * count)
    cache_path = file.get("pieces_path")
    if cache_path:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "wb") as cache:
            cache.write(pieces)
    output.extend(pieces)
    print(json.dumps({"type": "file_done", "index": file["index"]}), file=sys.stderr)
sys.stdout.buffer.write(output)
print(json.dumps({"type": "done", "bytes": sum(f["size"] for f in spec["files"])}), file=sys.stderr)
""",
        encoding="utf-8",
    )
    hasher.chmod(0o755)

    files = [
        maker_v6.MBFile("first.bin", 4, commit_sha="a" * 40),
        maker_v6.MBFile("second.bin", 4, commit_sha="a" * 40),
    ]
    pads = maker_v6._bep5_padding_sizes(files, 4)
    cache_dir = tmp_path / "cache"
    first_cache = maker_v6._piece_cache_path(
        cache_dir, "org", "repo", files[0], 4, pads[0][1]
    )
    maker_v6._write_piece_cache(first_cache, b"A" * 20)

    old_calls = os.environ.get("FAKE_HASHER_CALLS")
    os.environ["FAKE_HASHER_CALLS"] = str(calls_path)
    try:
        pieces, error = maker_v6.run_go_hasher(
            files, pads, 4, str(hasher), 2, 1024, 1, None,
            "https://example.invalid", "org", "repo", cache_dir=cache_dir,
        )
        pieces_again, error_again = maker_v6.run_go_hasher(
            files, pads, 4, str(hasher), 2, 1024, 1, None,
            "https://example.invalid", "org", "repo", cache_dir=cache_dir,
        )
    finally:
        if old_calls is None:
            os.environ.pop("FAKE_HASHER_CALLS", None)
        else:
            os.environ["FAKE_HASHER_CALLS"] = old_calls

    assert error is None
    assert error_again is None
    assert pieces == b"A" * 20 + b"B" * 20
    assert pieces_again == pieces
    calls = [json.loads(line) for line in calls_path.read_text().splitlines()]
    assert [[file["index"] for file in call["files"]] for call in calls] == [[1]]
