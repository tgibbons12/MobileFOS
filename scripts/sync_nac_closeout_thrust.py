"""Stage identical backend speed/thrust modules for NAC Closeout.

Usage: python3 scripts/sync_nac_closeout_thrust.py PLUGIN_PACKAGE OUTPUT_PACKAGE
The installed package is read only; inspect/test the staged package before copying.
"""
import argparse
import ast
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
SHARED_FILES = ('SPEEDOTHER.py', 'fleet_thrust_tables.py', 'boeing_737_thrust_tables.py',
                'b737_speed_policy.py', 'b737_speed_tables.json', 'b737_fppm_speed_tables.json',
                'b737_field_climb.py', 'b737_field_climb_tables.json', 'b737_takeoff_policy.py',
                'toliss_a32f_thrust_tables.py', 'toliss_a330_thrust_tables.py',
                'thrust_fallback.py', 'tps_layout.py', 'a330_odm_data.py')


def stage_plugin(plugin, output):
    source = (plugin / 'speedother.py').read_text()
    tree = ast.parse(source)
    helper = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == 'get_md8x_retraction_speeds')
    helper_source = ast.get_source_segment(source, helper)
    output.mkdir(parents=True, exist_ok=True)
    for name in SHARED_FILES:
        target = 'fleet_performance.py' if name == 'SPEEDOTHER.py' else name
        shutil.copy2(ROOT / name, output / target)
    # Only printer-specific presentation stays local. Numerical lookups
    # delegate directly to the byte-identical backend module.
    wrapper = '''"""NAC Closeout compatibility exports for shared fleet calculations."""
from .fleet_performance import (
    get_speed_other, get_reduced_thrust_n1, get_takeoff_thrust,
    lookup_b737_normal_speeds, lookup_b737_fppm_speeds, analyze_b737_field_climb, resolve_b737_takeoff,
    engine_family, derate_from_thrust_setting, _TAKEOFF_THRUST,
)


'''
    (output / 'speedother.py').write_text(wrapper + helper_source + '\n')
    for name in ('tps.py', 'pwb.py'):
        renderer = (plugin / name).read_text()
        if 'from .thrust_fallback import get_tps_thrust' not in renderer:
            renderer = renderer.replace('from .trimsetting import get_trim_setting',
                'from .thrust_fallback import get_tps_thrust\n'
                'from .trimsetting import get_trim_setting')
        renderer = renderer.replace('get_takeoff_thrust(', 'get_tps_thrust(')
        (output / name).write_text(renderer)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plugin', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    stage_plugin(args.plugin, args.output)
