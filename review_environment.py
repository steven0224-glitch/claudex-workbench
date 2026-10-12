"""Run the installed review skill with normal CLI environment and the same verdict checks."""
import importlib.util
from pathlib import Path
import sys


def review_command(original, provider, mode, *args):
    command = original(provider, mode, *args)
    if mode == 'build':
        return command
    if provider == 'codex':
        return command[2:] if command[:2] == ['-p', 'claudex-review'] else command
    result = []
    iterator = iter(command)
    for part in iterator:
        if part in ('--safe-mode', '--strict-mcp-config'):
            continue
        if part == '--mcp-config':
            next(iterator, None)
            continue
        if part in ('--tools', '--allowedTools'):
            tools = next(iterator, '')
            result.extend([part, ','.join(dict.fromkeys([*tools.split(','), 'Skill']))])
            continue
        result.append(part)
    if '--tools' not in result or '--allowedTools' not in result:
        raise RuntimeError('Review runner lacks explicit read-only Claude tool restrictions.')
    return result


def main():
    path = Path(sys.argv[1]).resolve()
    spec = importlib.util.spec_from_file_location('claudex_review_runner', path)
    if not spec or not spec.loader:
        raise RuntimeError('Installed review runner could not be loaded.')
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    original = runner.command
    runner.command = lambda provider, mode, *args: review_command(original, provider, mode, *args)
    return runner.main(sys.argv[2:])


if __name__ == '__main__':
    raise SystemExit(main())
