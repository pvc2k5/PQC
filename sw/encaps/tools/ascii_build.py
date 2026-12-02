"""Bien dich C khi duong dan du an co ky tu Unicode (vi du "F:\\dự án").

GCC/MinGW va arm-none-eabi-gcc tren Windows nhan tham so va thu muc hien hanh theo
bang ma ANSI, nen duong dan co dau bi doi thanh '?' va lenh build that bai.
Neu ROOT chi gom ky tu ASCII thi build tai cho. Neu khong, cac thu muc nguon can
thiet duoc sao chep sang thu muc tam ASCII, compiler chay o do voi duong dan
tuong doi, roi san pham duoc sao chep ve build_artifacts/ cua du an.
"""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile


def _ascii_base(root):
    for base in (Path(tempfile.gettempdir()), Path(root.anchor)):
        if str(base).isascii():
            return base
    raise SystemExit('Khong tim duoc thu muc tam ASCII; chuyen du an sang duong dan khong dau.')


def build_root(root, parts):
    """Tra ve thu muc goc de bien dich; sao chep `parts` neu ROOT co ky tu Unicode."""
    root = Path(root).resolve()
    if str(root).isascii():
        return root
    tag = hashlib.sha1(str(root).encode('utf-8')).hexdigest()[:8]
    stage = _ascii_base(root) / f'mlkem_link_build_{tag}'
    for part in parts:
        shutil.copytree(root / part, stage / part, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    return stage


def rel(path, base):
    """Duong dan tuong doi voi `base`, dau '/'; giu nguyen neu nam ngoai `base`."""
    path = Path(path)
    try:
        return path.resolve().relative_to(Path(base).resolve()).as_posix()
    except ValueError:
        return str(path)


def args_for(args, base):
    return [rel(a, base) if isinstance(a, Path) else str(a) for a in args]


def run(args, base, check=False):
    """Chay compiler tai `base`; moi Path trong `base` duoc doi thanh duong dan tuong doi."""
    return subprocess.run(args_for(args, base), capture_output=True, text=True, cwd=base, check=check)


def copy_back(source_dir, target_dir):
    """Sao chep san pham build tu thu muc tam ve du an (bo qua neu cung thu muc)."""
    source_dir, target_dir = Path(source_dir).resolve(), Path(target_dir).resolve()
    if source_dir != target_dir:
        shutil.copytree(source_dir, target_dir, dirs_exist_ok=True)
