"""Deterministic reads inside the reviewer's OS context; no model invocation."""
import json
from pathlib import Path
import sys


def check_files(paths):
    results = []
    for name in dict.fromkeys(paths):
        item = {'path': name}
        try:
            with Path(name).open('rb') as stream:
                stream.read(4096)
                item['readable'] = True
        except OSError as exc:
            item['error'] = f'{type(exc).__name__}: {exc}'
        results.append(item)
    return results


if __name__ == '__main__':
    paths = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    print(json.dumps(check_files(paths), ensure_ascii=False))
