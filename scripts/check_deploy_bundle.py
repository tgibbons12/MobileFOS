"""Complete local Python imports and boot-check a disposable deployment bundle."""
import ast
import re
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def prepare(stage):
    stage = Path(stage).resolve()
    if stage == ROOT or not (stage / 'server.py').is_file():
        raise ValueError('Use a disposable deployment bundle containing server.py')
    if (stage / 'data' / 'NAC SMART ROUTES.xlsx').exists():
        raise ValueError('Duplicate timetable workbook: keep only root NAC SMART ROUTES.xlsx')
    # `railway up` uploads the bundle as the whole build context — it does NOT
    # overlay the running image — so a bundle without the build manifest builds
    # an image with no dependencies and crashes on the first third-party
    # import. This check exists because that happened: a bundle validated
    # cleanly here, then production returned 502 on
    # ModuleNotFoundError: No module named 'airportsdata'. The boot check below
    # cannot catch it, because it runs against the local venv where every
    # dependency is already installed.
    # Release generators are imported by NAME at runtime (release_engine
    # .load_format -> OFP_FORMATS), so the import walk below cannot see them
    # and a bundle without them deploys an app where every format except the
    # statically-imported one reports "unavailable" in Settings. That shipped
    # once. Read the names from the source of truth rather than hardcoding.
    try:
        formats = {}
        for line in (ROOT / 'release_engine.py').read_text().splitlines():
            if line.strip().startswith('OFP_FORMATS'):
                formats = {}
            m = re.match(r'\s*"([a-z]+)":\s*"(MASTERLOG[A-Za-z_]*)"', line)
            if m:
                formats[m.group(1)] = m.group(2)
        missing = sorted(f'{mod}.py' for mod in set(formats.values())
                         if (ROOT / f'{mod}.py').is_file() and not (stage / f'{mod}.py').is_file())
        if missing:
            raise ValueError(
                'Release generator module(s) missing from the bundle: ' + ', '.join(missing)
                + '. release_engine.load_format() imports these by name, so the import '
                  'walk cannot find them; copy them in or those OFP formats deploy as '
                  'unavailable.')
        if formats:
            print(f'Release generators verified: {len(set(formats.values()))} module(s)', flush=True)
    except ValueError:
        raise
    except Exception as exc:
        print(f'Could not verify release generators: {type(exc).__name__}', flush=True)

    for name in ('requirements.txt', 'Procfile', 'railway.json'):
        source = ROOT / name
        if not source.is_file():
            continue
        if not (stage / name).is_file():
            raise ValueError(
                f'{name} is missing from the bundle. railway up replaces the build '
                f'context rather than overlaying it, so a bundle without it deploys '
                f'an image with no dependencies. Copy {name} into the bundle.')
        if (stage / name).read_bytes() != source.read_bytes():
            print(f'Note: bundled {name} differs from the working tree', flush=True)
    master = ROOT / 'NAC SMART ROUTES.xlsx'
    bundled = stage / master.name
    if master.is_file():
        digest = hashlib.sha256(master.read_bytes()).hexdigest()
        if not bundled.is_file() or hashlib.sha256(bundled.read_bytes()).hexdigest() != digest:
            raise ValueError('Deployment timetable is missing or stale; copy the current NAC SMART ROUTES.xlsx into the bundle')
        print('Current master timetable verified:', digest[:16], flush=True)
    pending = list(stage.glob('*.py'))
    seen = set()
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                module = name.split('.')[0] + '.py'
                source, target = ROOT / module, stage / module
                if source.is_file() and not target.exists():
                    shutil.copy2(source, target)
                    pending.append(target)
                    print('Included runtime dependency:', module, flush=True)
    if (stage / 'cabin_zone_report.py').is_file():
        assets = ('assets/fonts/caveat/Caveat.ttf', 'assets/fonts/caveat/OFL.txt',
                  'assets/forms/cabin-zone-original.png',
                  'assets/operator-logos/EMY.png', 'assets/operator-logos/RBD.png')
        for relative in assets:
            source, target = ROOT / relative, stage / relative
            if not source.is_file():
                raise ValueError('Missing cabin report asset: ' + relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        print('Cabin report assets included', flush=True)
    env = dict(os.environ, DATABASE_URL='sqlite:///:memory:',
               SECRET_KEY='isolated-deployment-preflight', FOS_ENV='development')
    # Isolated mode excludes the working checkout and inherited PYTHONPATH.
    code = ('import sys; sys.path.insert(0, sys.argv[1]); import server; '
            'response=server.app.test_client().get("/health"); '
            'assert response.status_code == 200, response.status_code; '
            'print("Bundle startup/health passed:", response.json["version"])')
    subprocess.run([sys.executable, '-I', '-c', code, str(stage)], cwd=stage,
                   env=env, check=True)


if __name__ == '__main__':
    prepare(sys.argv[1])
