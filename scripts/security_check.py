#!/usr/bin/env python3
"""Static security checks for deployment files and accidental secrets. No network, no Docker.

Run: python3 scripts/security_check.py   (exit status 1 when a problem is found)
The compose parser is deliberately small: it understands the block style used in compose.yaml.
"""
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_VOLUMES = {'./input', './output', './projects', './library'}
SECRET_PATTERNS = {
    'AWS access key': re.compile(r'\b(AKIA|ASIA)[0-9A-Z]{16}\b'),
    'Anthropic API key': re.compile(r'sk-ant-[A-Za-z0-9_-]{20,}'),
    'GitHub token': re.compile(r'\b(gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{40,})'),
    'private key': re.compile(r'-----BEGIN (RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY'),
    'Facebook access token': re.compile(r'\bEAA[A-Za-z0-9]{60,}'),
}
SKIP_DIRS = {'.git', '.venv', '__pycache__', 'node_modules', 'input', 'output', 'projects', 'library'}


def _strip_comments(text):
    return '\n'.join(line for line in text.splitlines() if not line.lstrip().startswith('#'))


def _block(text, header, indent):
    """Lines nested under `header:` found at the given indentation."""
    out, inside = [], False
    for line in text.splitlines():
        if inside:
            if line.strip() and len(line) - len(line.lstrip()) <= indent:
                break
            out.append(line)
        elif re.match(' ' * indent + re.escape(header) + r':(\s.*)?$', line):
            inside = True
    return '\n'.join(out)


def _items(block, key, indent=4):
    """Values of a service key written inline ([a, b]) or as a dashed list."""
    m = re.search(rf'^ {{{indent}}}{key}:\s*(\[.*\])\s*$', block, re.M)
    if m:
        raw = m.group(1)[1:-1].split(',')
    else:
        raw = re.findall(r'^\s*-\s*(.+)$', _block(block, key, indent), re.M)
    return [x.strip().strip('"\'') for x in raw if x.strip()]


def check_compose(text):
    text = _strip_comments(text)
    problems = []
    if re.search(r'docker\.sock|/var/run/docker', text):
        problems.append('compose mounts or mentions the Docker socket')
    for bad in (r'privileged:\s*true', r'network_mode:\s*["\']?host', r'pid:\s*["\']?host', r'cap_add:'):
        if re.search(bad, text):
            problems.append(f'compose uses a forbidden setting: {bad}')
    anchor = ''
    if 'x-hardening:' in text:  # indent the shared mapping to service-key depth
        shared = _block(text.replace('x-hardening: &hardening', 'x-hardening:'), 'x-hardening', 0)
        anchor = '\n'.join('  ' + line for line in shared.splitlines())
    services = _block(text, 'services', 0)
    names = re.findall(r'^  ([\w-]+):\s*$', services, re.M)
    if not names:
        return problems + ['compose has no services']
    for name in names:
        block = _block(services, name, 2)
        if '<<: *hardening' in block:
            block += '\n' + anchor
        for pattern, label in ((r'read_only:\s*true', 'read_only'), (r'cap_drop:\s*\[\s*ALL\s*\]', 'cap_drop ALL'),
                               (r'no-new-privileges', 'no-new-privileges'), (r'pids_limit:', 'pids_limit'),
                               (r'mem_limit:', 'mem_limit'), (r'user:\s*["\']?1000:1000', 'non-root user')):
            if not re.search(pattern, block):
                problems.append(f'{name}: missing {label}')
        for port in _items(block, 'ports'):
            if not port.startswith('127.0.0.1:'):
                problems.append(f'{name}: port not bound to loopback: {port}')
        if re.search(r'^\s+ports:', block, re.M) and not _items(block, 'ports'):
            problems.append(f'{name}: ports could not be verified')
        for volume in _items(block, 'volumes'):
            if volume.split(':')[0] not in ALLOWED_VOLUMES:
                problems.append(f'{name}: unexpected volume {volume}')
        if not re.search(r'network_mode:\s*none', block):
            networks = _items(block, 'networks')
            if not networks:
                problems.append(f'{name}: uses the default (Internet-connected) network')
            for net in networks:
                spec = _block(_block(text, 'networks', 0), net, 2)
                if not re.search(r'enable_ip_masquerade:\s*["\']false', spec):
                    problems.append(f'{name}: network {net} allows outbound NAT')
    return problems


def check_dockerfile(text):
    text = _strip_comments(text)
    problems = []
    users = re.findall(r'^USER\s+(\S+)', text, re.M)
    if not users or users[-1].split(':')[0] in ('root', '0'):
        problems.append('Dockerfile does not end as a non-root user')
    for line in re.findall(r'^(?:COPY|ADD)\s+(.+)$', text, re.M):
        sources = [s for s in line.split()[:-1] if not s.startswith('--')]
        for s in sources:
            if s.rstrip('/') not in ('studio', 'web', 'requirements-optional.txt'):
                problems.append(f'Dockerfile copies unexpected path: {s}')
    if re.search(r'^ADD\s', text, re.M):
        problems.append('Dockerfile uses ADD')
    if not re.search(r'^HEALTHCHECK\s', text, re.M):
        problems.append('Dockerfile has no HEALTHCHECK')
    return problems


def check_ignores(gitignore, dockerignore):
    problems = []
    git = {line.strip() for line in gitignore.splitlines()}
    for entry in ('.env', '.venv/', 'input/*', 'output/*', 'projects/*', 'library/*'):
        if entry not in git:
            problems.append(f'.gitignore is missing {entry}')
    lines = [x.strip() for x in dockerignore.splitlines() if x.strip() and not x.startswith('#')]
    if '*' in lines:  # allow-list style
        for line in lines:
            if line.startswith('!') and line[1:].rstrip('/') not in ('studio', 'web', 'requirements-optional.txt'):
                problems.append(f'.dockerignore re-includes {line[1:]}')
    else:
        for entry in ('.env', '.venv', 'input', 'output', 'projects', 'library'):
            if entry not in lines:
                problems.append(f'.dockerignore is missing {entry}')
    return problems


def scan_secrets(root):
    problems = []
    for folder, dirs, files in os.walk(root):
        rel = Path(folder).relative_to(root)
        dirs[:] = [d for d in dirs if not (rel == Path('.') and d in SKIP_DIRS)
                   and d not in ('.git', '.venv', '__pycache__', 'node_modules')
                   and (rel / d) != Path('tests/fixtures')]
        for name in files:
            p = Path(folder) / name
            if p.is_symlink() or p.stat().st_size > 2 * 1024 * 1024:
                continue
            data = p.read_bytes()
            if b'\0' in data[:4096]:
                continue
            text = data.decode('utf-8', 'ignore')
            for label, pattern in SECRET_PATTERNS.items():
                if pattern.search(text):
                    problems.append(f'possible {label} in {p.relative_to(root)}')
    return problems


def run_all(root=ROOT):
    root = Path(root)

    def read(name):
        return (root / name).read_text(encoding='utf-8')

    return (check_compose(read('compose.yaml')) + check_dockerfile(read('Dockerfile'))
            + check_ignores(read('.gitignore'), read('.dockerignore')) + scan_secrets(root))


def main():
    problems = run_all()
    for p in problems:
        print('FAIL:', p)
    print(f'{len(problems)} problem(s)' if problems else 'Static security checks passed (runtime not verified).')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
