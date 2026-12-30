#!/usr/bin/env python3
"""Generate distinct .plugin source files with exact Exteragram/SDK metadata."""
import ast
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "motion_blur.py"
TARGETS = {
    "13.1.1": "1.4.6.3",
    "13.2.2": "1.4.6.5",
}


def main():
    source = SOURCE.read_text(encoding="utf-8")
    for app_version, sdk_version in TARGETS.items():
        output = source
        output, app_count = re.subn(
            r'^__app_version__ = .*?$',
            '__app_version__ = "==%s"' % app_version,
            output,
            count=1,
            flags=re.MULTILINE,
        )
        output, sdk_count = re.subn(
            r'^__sdk_version__ = .*?$',
            '__sdk_version__ = ">=%s"' % sdk_version,
            output,
            count=1,
            flags=re.MULTILINE,
        )
        if app_count != 1 or sdk_count != 1:
            raise SystemExit("Could not specialize compatibility metadata for %s" % app_version)
        ast.parse(output, filename="motion_blur.plugin", feature_version=(3, 11))
        target_dir = ROOT / "builds" / ("exteragram-" + app_version)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / ("motion_blur-exteragram-%s.plugin" % app_version)
        target.write_text(output, encoding="utf-8")
        print("Generated %s (app ==%s, SDK >=%s)" % (target.relative_to(ROOT), app_version, sdk_version))
        subprocess.run(
            ["python3", str(ROOT / "tools" / "check_plugin.py"), str(target)],
            cwd=str(ROOT),
            check=True,
        )


if __name__ == "__main__":
    main()
