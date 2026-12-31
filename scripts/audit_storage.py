"""Automated storage and hygiene audit for Higgs_clone DATA_ROOT."""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from cleanup_temp import resolve_data_root

DEFAULT_MAX_TOTAL_GB = 65.0
DEFAULT_LARGE_WEIGHT_THRESHOLD = 50 * 1024 * 1024  # 50 MB


@dataclass
class AuditReport:
    """Structured storage & hygiene audit result."""

    data_root: str
    total_bytes: int
    total_gb: float
    breakdown_gb: dict[str, float]
    temp_empty: bool
    temp_entries: list[str]
    png_sequences_in_clips_or_exports: list[str]
    duplicate_hf_weights: list[str]
    duplicate_comfy_weights: list[str]
    max_total_gb: float
    violations: list[str] = field(default_factory=list)
    passed: bool = False


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _dirs, files in os.walk(path):
        for fname in files:
            fpath = Path(root) / fname
            try:
                total += fpath.stat().st_size
            except OSError:
                pass
    return total


def _find_large_files(root_dir: Path, threshold_bytes: int) -> list[str]:
    if not root_dir.is_dir():
        return []
    found: list[str] = []
    for p in sorted(root_dir.rglob("*")):
        if p.is_file():
            try:
                if p.stat().st_size > threshold_bytes:
                    found.append(str(p))
            except OSError:
                pass
    return found


def audit_data_root(
    data_root: str | Path,
    *,
    hf_cache_dir: str | Path | None = None,
    max_total_gb: float = DEFAULT_MAX_TOTAL_GB,
    large_weight_threshold_bytes: int = DEFAULT_LARGE_WEIGHT_THRESHOLD,
) -> AuditReport:
    """Audit DATA_ROOT size, temp/ emptiness, absence of PNG sequences, and duplicate caches."""
    root = Path(data_root)
    resolved_hf = (
        Path(hf_cache_dir)
        if hf_cache_dir is not None
        else Path.home() / ".cache" / "huggingface"
    )

    breakdown_bytes: dict[str, int] = {}
    if root.is_dir():
        for child in sorted(root.iterdir()):
            breakdown_bytes[child.name] = _dir_size_bytes(child)
    total_bytes = sum(breakdown_bytes.values())
    total_gb = round(total_bytes / (1024**3), 3)
    breakdown_gb = {
        name: round(sz / (1024**3), 3) for name, sz in breakdown_bytes.items()
    }

    temp_dir = root / "temp"
    temp_entries: list[str] = []
    if temp_dir.is_dir():
        temp_entries = [str(p.name) for p in sorted(temp_dir.iterdir())]
    temp_empty = len(temp_entries) == 0

    png_sequences: list[str] = []
    for folder in (root / "media" / "clips", root / "media" / "exports"):
        if folder.is_dir():
            for p in sorted(folder.rglob("*")):
                if p.is_file() and p.suffix.lower() == ".png":
                    png_sequences.append(str(p))

    duplicate_hf_weights = _find_large_files(
        resolved_hf, large_weight_threshold_bytes
    )
    duplicate_comfy_weights = _find_large_files(
        root / "comfyui" / "models", large_weight_threshold_bytes
    )

    violations: list[str] = []
    if not root.is_dir():
        violations.append(f"DATA_ROOT does not exist: {root}")
    if total_gb > max_total_gb:
        violations.append(
            f"DATA_ROOT size {total_gb:.2f} GB exceeds target limit {max_total_gb:.2f} GB"
        )
    if not temp_empty:
        violations.append(
            f"DATA_ROOT/temp is not empty: {temp_entries}"
        )
    if png_sequences:
        violations.append(
            f"Raw PNG files found in clips/ or exports/: {png_sequences}"
        )
    if duplicate_hf_weights:
        violations.append(
            f"Large weights found in HuggingFace cache: {duplicate_hf_weights}"
        )
    if duplicate_comfy_weights:
        violations.append(
            f"Large weights found inside comfyui/models: {duplicate_comfy_weights}"
        )

    return AuditReport(
        data_root=str(root),
        total_bytes=total_bytes,
        total_gb=total_gb,
        breakdown_gb=breakdown_gb,
        temp_empty=temp_empty,
        temp_entries=temp_entries,
        png_sequences_in_clips_or_exports=png_sequences,
        duplicate_hf_weights=duplicate_hf_weights,
        duplicate_comfy_weights=duplicate_comfy_weights,
        max_total_gb=max_total_gb,
        violations=violations,
        passed=len(violations) == 0,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit DATA_ROOT disk usage and storage hygiene."
    )
    parser.add_argument(
        "--data-root",
        default=None,
        help="Path to DATA_ROOT (defaults to DATA_ROOT env, .env, or C:\\Higgs_clone_data).",
    )
    parser.add_argument(
        "--max-gb",
        type=float,
        default=DEFAULT_MAX_TOTAL_GB,
        help="Maximum allowed DATA_ROOT size in GB (default: 65.0).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print full audit report as JSON.",
    )
    args = parser.parse_args(argv)

    data_root = resolve_data_root(args.data_root)
    report = audit_data_root(data_root, max_total_gb=args.max_gb)

    if args.json:
        print(json.dumps(report.__dict__, indent=2))
    else:
        print(f"=== Higgs_clone Storage Audit ({report.data_root}) ===")
        print(f"Total DATA_ROOT size : {report.total_gb:.3f} GB (limit: {report.max_total_gb:.1f} GB)")
        for name, gb in report.breakdown_gb.items():
            print(f"  - {name:<12}: {gb:.3f} GB")
        print(f"temp/ empty          : {report.temp_empty}")
        print(f"PNGs in clips/exports: {len(report.png_sequences_in_clips_or_exports)}")
        print(f"Duplicate HF weights : {len(report.duplicate_hf_weights)}")
        print(f"Duplicate Comfy wts  : {len(report.duplicate_comfy_weights)}")
        if report.violations:
            print("VIOLATIONS:")
            for v in report.violations:
                print(f"  [FAIL] {v}")
        else:
            print("Status               : PASSED")

    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
