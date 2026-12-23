"""导出真实试点的假名化分析数据集。

用法：
  PILOT_PSEUDONYM_SALT='至少16字符随机盐' python scripts/export_pilot_dataset.py \
      --db postgresql://... --cohort-id networks-2026 --since 2026-03-01T00:00:00Z \
      --until 2026-06-30T23:59:59Z --out /secure/pilot/derived/20260630

更推荐把盐写入权限 600 的独立文件，通过 --salt-file 读取，避免进入 Shell 历史。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.ai_edu.db import Database  # noqa: E402
from packages.ai_edu.pilot_export import export_pilot_dataset  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导出假名化试点数据与 SHA-256 清单")
    parser.add_argument("--db", default=None, help="只读数据库 DSN；默认 AI_EDU_DB_URL")
    parser.add_argument("--cohort-id", required=True, help="批次标识，例如 networks-2026-spring")
    parser.add_argument("--since", default=None, help="起始 UTC 时间 ISO8601（含）")
    parser.add_argument("--until", default=None, help="结束 UTC 时间 ISO8601（含）")
    parser.add_argument("--out", required=True, help="新快照目录；必须为空或不存在")
    parser.add_argument("--salt-file", default=None, help="权限 600 的假名化盐文件；也可用 PILOT_PSEUDONYM_SALT")
    args = parser.parse_args(argv)

    salt = os.environ.get("PILOT_PSEUDONYM_SALT", "").strip()
    if args.salt_file:
        path = Path(args.salt_file)
        if os.name != "nt" and path.stat().st_mode & 0o077:
            print("盐文件权限过宽，请执行 chmod 600", file=sys.stderr)
            return 2
        salt = path.read_text(encoding="utf-8").strip()
    if len(salt) < 16:
        print("缺少假名化盐：请设置 PILOT_PSEUDONYM_SALT 或 --salt-file（至少16字符）", file=sys.stderr)
        return 2

    db = Database(args.db)
    manifest = export_pilot_dataset(
        db,
        args.out,
        salt=salt,
        cohort_id=args.cohort_id,
        since=args.since,
        until=args.until,
    )
    print(json.dumps({"ok": True, "out": args.out, **manifest}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
