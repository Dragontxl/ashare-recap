# -*- coding: utf-8 -*-
"""retention_plan 纯函数单测（含历史回补延迟清理）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from publish_r2 import retention_plan  # noqa: E402


def test_steady_state():
    # 常态：已有 [25,24]，上传 25 → 只留 25/24
    plan = retention_plan(["20261225", "20261224"], "20261225")
    assert plan["keep"] == ["20261224", "20261225"], plan
    assert plan["delete"] == [], plan


def test_backfill_defer():
    # 历史回补 23（已有 25/24）：本次上传 23，不清理（延迟）
    plan = retention_plan(["20261225", "20261224"], "20261223")
    assert plan["keep"] == ["20261223", "20261224", "20261225"], plan
    assert plan["delete"] == [], plan


def test_backfill_cleans_next_run():
    # 下次运行上传 26（已有 23/24/25）：23/24 被清理，只留 25/26
    plan = retention_plan(["20261223", "20261224", "20261225"], "20261226")
    assert plan["keep"] == ["20261225", "20261226"], plan
    assert plan["delete"] == ["20261223", "20261224"], plan


def test_single():
    plan = retention_plan([], "20261225")
    assert plan["keep"] == ["20261225"], plan
    assert plan["delete"] == [], plan


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS {name}")
    print("all retention tests passed")
