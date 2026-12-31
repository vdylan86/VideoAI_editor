"""Automated storage and hygiene audit for Higgs_clone DATA_ROOT."""

from __future__ import annotations

import argparse, json, sys
from dataclasses import dataclass, field
from pathlib import Path

from _common import find_large_files
from cleanup_temp import _path_size, resolve_data_root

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

def audit_data_root(
    data_root: str | Path, *, hf_cache_dir: str | Path | None = None,
    max_total_gb: float = DEFAULT_MAX_TOTAL_GB, large_weight_threshold_bytes: int = DEFAULT_LARGE_WEIGHT_THRESHOLD,
) -> AuditReport:
    """Audit DATA_ROOT size, temp/ emptiness, absence of PNG sequences, and duplicate caches."""
    root = Path(data_root)
    resolved_hf = Path(hf_cache_dir) if hf_cache_dir is not None else Path.home() / ".cache" / "huggingface"
    breakdown_bytes = {c.name: _path_size(c) for c in sorted(root.iterdir())} if root.is_dir() else {}
    total_bytes = sum(breakdown_bytes.values())
    total_gb = round(total_bytes / (1024**3), 3)
    breakdown_gb = {name: round(sz / (1024**3), 3) for name, sz in breakdown_bytes.items()}
    temp_dir = root / "temp"
    temp_entries = [p.name for p in sorted(temp_dir.iterdir())] if temp_dir.is_dir() else []
    temp_empty = not temp_entries
    png_sequences = [str(p) for f in (root / "media" / "clips", root / "media" / "exports") if f.is_dir() for p in sorted(f.rglob("*")) if p.is_file() and p.suffix.lower() == ".png"]
    duplicate_hf = find_large_files(resolved_hf, large_weight_threshold_bytes)
    duplicate_comfy = find_large_files(root / "comfyui" / "models", large_weight_threshold_bytes)

    violations = [msg for cond, msg in (
        (not root.is_dir(), f"DATA_ROOT does not exist: {root}"),
        (total_gb > max_total_gb, f"DATA_ROOT size {total_gb:.2f} GB exceeds target limit {max_total_gb:.2f} GB"),
        (not temp_empty, f"DATA_ROOT/temp is not empty: {temp_entries}"),
        (bool(png_sequences), f"Raw PNG files found in clips/ or exports/: {png_sequences}"),
        (bool(duplicate_hf), f"Large weights found in HuggingFace cache: {duplicate_hf}"),
        (bool(duplicate_comfy), f"Large weights found inside comfyui/models: {duplicate_comfy}"),
    ) if cond]
    return AuditReport(
        data_root=str(root), total_bytes=total_bytes, total_gb=total_gb, breakdown_gb=breakdown_gb,
        temp_empty=temp_empty, temp_entries=temp_entries, png_sequences_in_clips_or_exports=png_sequences,
        duplicate_hf_weights=duplicate_hf, duplicate_comfy_weights=duplicate_comfy,
        max_total_gb=max_total_gb, violations=violations, passed=not violations,
    )

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Audit DATA_ROOT disk usage and storage hygiene.")
    p.add_argument("--data-root", default=None, help="Path to DATA_ROOT (defaults to DATA_ROOT env, .env, or C:\\Higgs_clone_data).")
    p.add_argument("--max-gb", type=float, default=DEFAULT_MAX_TOTAL_GB, help="Maximum allowed DATA_ROOT size in GB (default: 65.0).")
    p.add_argument("--json", action="store_true", help="Print full audit report as JSON.")
    args = p.parse_args(argv)
    report = audit_data_root(resolve_data_root(args.data_root), max_total_gb=args.max_gb)
    if args.json:
        print(json.dumps(report.__dict__, indent=2))
    else:
        print(f"=== Higgs_clone Storage Audit ({report.data_root}) ===\nTotal DATA_ROOT size : {report.total_gb:.3f} GB (limit: {report.max_total_gb:.1f} GB)")
        for name, gb in report.breakdown_gb.items():
            print(f"  - {name:<12}: {gb:.3f} GB")
        print(f"temp/ empty          : {report.temp_empty}\nPNGs in clips/exports: {len(report.png_sequences_in_clips_or_exports)}\nDuplicate HF weights : {len(report.duplicate_hf_weights)}\nDuplicate Comfy wts  : {len(report.duplicate_comfy_weights)}")
        print("VIOLATIONS:\n" + "\n".join(f"  [FAIL] {v}" for v in report.violations) if report.violations else "Status               : PASSED")
    return 0 if report.passed else 1

if __name__ == "__main__":
    sys.exit(main())
