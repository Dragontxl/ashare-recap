# -*- coding: utf-8 -*-
"""片段修改重跑：只改写被选中的段，其余段/模块复用。

输入编辑请求（JSON，由管理页写入 R2 combine-work/<date>/edits/<editId>.json）：
  {
    "date": "20261231",
    "editId": "...",
    "actor": "admin",
    "force": false,                     # 可选：强制通过事实/触发词校验（记入报告）
    "edits": [
      {"module": "pqjy", "localIndex": 1, "mode": "text", "text": "新的解说词..."},
      {"module": "lhbfp", "localIndex": 2, "mode": "llm", "instruction": "把XX改成YY"},
      {"module": "card", "localIndex": 0, "mode": "text", "text": "新的开场词..."}
    ]
  }

流程（依赖 prep.zip 解压后的工作区）：
  1. 定位段 → 文本模式 / LLM 辅助生成新解说词 → 硬校验（禁用词/关键事实数字/揭示触发词）
  2. 写回模块 script.json（或 cards.json）+ 同步 audio_manifest（仅改动段失效）
  3. build_audio（段级 text_hash 复用：只对改动段重新 TTS）
  4. 只对改动模块重跑模块 build_timeline（更新揭示帧/模块时间轴）
  5. build_timeline.build(module_props_override=...) 重装配 combined（其余模块复用）
  6. build_article + article_check + consistency + voice_gate（失败即阻断，force 可降级为警告）
  7. 计算 clip 计划（signature 对比旧 manifest）→ 只有被改段的 clip 需要重渲染

用法：
    python scripts/apply_edit.py --date 20261231 --edit data/20261231/edit_request.json \
        --edit-id <editId> [--old-manifest data/20261231/old_manifest.json] [--no-upload]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from common import (
    MODULES,
    ROOT,
    agnes_chat,
    data_dir,
    extract_json_object,
    module_data_dir,
    module_public_dir,
    normalize_date,
    now_iso,
    public_dir,
    read_json,
    setup_stdio,
    write_json,
)
from clips import build_clip_plan, compute_plan
import rewrite as rw

PY = sys.executable


# ---------------------------------------------------------------------------
# 校验辅助
# ---------------------------------------------------------------------------

def _canonical_missing_nums(old_text: str, new_text: str, module: str, meta: dict, facts: dict) -> list[str]:
    """原文本中出现过的关键事实数字，编辑后不得丢失（不强迫新增数字）。"""
    if module == "card":
        return []
    need: list[str] = []
    if module == "jhjj" and meta.get("kind") == "opening":
        auc = facts.get("auction") or {}
        for k in ("limitUpCount", "limitDownCount", "upCount"):
            v = auc.get(k)
            if v is not None and str(v) in (old_text or ""):
                need.append(str(v))
    elif module in ("zjzhw", "pmfp"):
        sh = (facts.get("index") or {}).get("sh") or {}
        close = facts.get("close") or {}
        if sh.get("close") is not None:
            v = f"{float(sh['close']):.2f}"
            if v in (old_text or ""):
                need.append(v)
        if module == "zjzhw" and close.get("limitUp") is not None:
            v = str(close["limitUp"])
            if v in (old_text or ""):
                need.append(v)
    return [n for n in need if n not in (new_text or "")]


def _missing_triggers(text: str, required: tuple[str, ...]) -> list[str]:
    if not required:
        return []
    rt = rw.rt
    return [rt.trigger_display(t) for t in required if rt.find_trigger(text or "", t) is None]


def _forbidden_hits(text: str) -> list[str]:
    return [w for w in rw.FORBIDDEN if w in (text or "")]


def _finalize_text(new_text: str, old_text: str, module: str, meta: dict, facts: dict,
                   required: tuple[str, ...], *, force: bool) -> tuple[str, list[str]]:
    """清洗 + 校验。返回 (final_text, warnings)；硬错误抛 RuntimeError。"""
    warnings: list[str] = []
    text = (new_text or "").strip()
    if len(text) < 8:
        raise RuntimeError(f"新解说词过短（{len(text)} 字）")
    scrubbed = rw.scrub(text)
    if scrubbed != text:
        warnings.append("已按规则清洗禁用词/语气词")
    text = scrubbed
    if len(text) < 8:
        raise RuntimeError("清洗后解说词过短")
    hits = _forbidden_hits(text)
    if hits:
        raise RuntimeError(f"命中禁用词: {hits}")

    miss_canon = _canonical_missing_nums(old_text, text, module, meta, facts)
    if miss_canon:
        msg = f"丢失关键事实数字: {miss_canon}"
        if force:
            warnings.append(msg + "（force 已放行）")
        else:
            raise RuntimeError(msg)

    miss = _missing_triggers(text, required)
    if miss:
        msg = f"缺失揭示触发词: {miss}"
        if force:
            warnings.append(msg + "（force 已放行）")
        else:
            raise RuntimeError(msg + "（画面揭示依赖触发词；如确需删除请勾选强制覆盖）")

    if module == "zjzhw" and meta.get("kind") == "closing" and rw.FINAL_LINE not in text:
        text = rw.scrub(text.rstrip("。！!；;，, ") + "。" + rw.FINAL_LINE)
    if module == "zjzhw" and meta.get("kind") == "closing":
        if "上证指数" in text or re.search(r"收于\s*\d", text):
            warnings.append("总结展望收尾段出现上证指数点位（与既有口径不一致，仅提示）")
    return text, warnings


def _llm_edit(module: str, meta: dict, old_text: str, instruction: str, facts: dict,
              links: dict, required: tuple[str, ...], *, attempts: int = 3) -> tuple[str, list[str]]:
    """LLM 辅助：按管理员要求改写本段解说词（复用 rewrite.py 的系统提示与硬校验）。"""
    base = rw._build_prompt(module, meta, old_text, facts, links)
    prompt = (
        base
        + f"\n管理员修改要求（只改本段，其余事实/口径保持不变）：{instruction}\n"
        + "必须保留原文中出现的全部数字、股票名、板块名、时间点与揭示触发词；"
        + "不得出现投资建议/预测措辞。只输出严格 JSON（无 markdown 代码块）：{\"narration\":\"...\"}。"
    )
    system = rw._SYS + " 本次为管理员定向修改：严格落实管理员修改要求，不得改动要求之外的事实。"
    last = ""
    for _ in range(attempts):
        try:
            content, _ = agnes_chat(
                [{"role": "system", "content": system},
                 {"role": "user", "content": prompt}],
                max_tokens=1600, temperature=0.3, json_mode=True, verbose=False,
            )
            obj = extract_json_object(content)
            nar = obj.get("narration")
            if not isinstance(nar, str) or len(nar.strip()) < 8:
                last = "narration 过短"
                continue
            nar = rw.scrub(nar.strip())
            if rw.hit_forbidden(nar):
                last = f"命中禁用词 {rw.hit_forbidden(nar)}"
                continue
            miss = _canonical_missing_nums(old_text, nar, module, meta, facts)
            if miss:
                last = f"丢失关键事实数字 {miss}"
                continue
            mt = _missing_triggers(nar, required)
            if mt:
                last = f"缺失揭示触发词 {mt}"
                continue
            return nar, []
        except Exception as e:  # noqa: BLE001
            last = str(e)[:200]
    raise RuntimeError(f"LLM 编辑失败（已重试 {attempts} 次）: {last}")


# ---------------------------------------------------------------------------
# 子脚本执行
# ---------------------------------------------------------------------------

def _run(args: list[str], cwd: Path | None = None, check: bool = True) -> tuple[int, str]:
    res = subprocess.run(
        args, cwd=str(cwd or ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    tail = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()[-1500:]
    print(f"[apply_edit] $ {' '.join(args)} → rc={res.returncode}", flush=True)
    if res.returncode != 0:
        print(tail, flush=True)
    if check and res.returncode != 0:
        raise RuntimeError(f"命令失败 rc={res.returncode}: {' '.join(args)}\n{tail}")
    return res.returncode, tail


def _write_github_output(pairs: dict[str, str]) -> None:
    gh = os.environ.get("GITHUB_OUTPUT")
    if not gh:
        return
    with open(gh, "a", encoding="utf-8") as f:
        for k, v in pairs.items():
            f.write(f"{k}={v}\n")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def apply(date: str, edit: dict, *, edit_id: str = "", old_manifest_path: str = "",
          no_upload: bool = False) -> dict:
    date = normalize_date(date)
    force = bool(edit.get("force"))
    edits = edit.get("edits") or []
    if not edits:
        raise RuntimeError("编辑请求为空（edits 为空）")

    facts = read_json(data_dir(date) / "facts.json") or {}
    links = read_json(data_dir(date) / "links.json") or {"catalysts": []}
    old_props = read_json(public_dir(date) / "video_props.json")
    if not old_props:
        raise RuntimeError(f"缺少旧 combined video_props: {public_dir(date) / 'video_props.json'}")

    cards_path = data_dir(date) / "combined" / "cards.json"
    cards_doc = read_json(cards_path) or {"cards": []}
    cards = cards_doc.get("cards") or []
    scripts = {m: read_json(module_data_dir(m, date) / "script.json") for m in MODULES}

    results: list[dict] = []
    all_warnings: list[str] = []
    dirty_modules: set[str] = set()
    cards_dirty = False

    for e in edits:
        module = str(e.get("module") or "")
        mode = str(e.get("mode") or "text")
        instruction = str(e.get("instruction") or "")
        local_index = int(e.get("localIndex") if e.get("localIndex") is not None else 0)

        if module == "card":
            card_key = str(e.get("cardKey") or "card_00")
            card = next((c for c in cards if c.get("cardKey") == card_key), None)
            if card is None:
                raise RuntimeError(f"卡片不存在: {card_key}")
            old_text = str(card.get("narration") or "")
            meta = {"kind": card.get("kind", "opening"),
                    "title": card.get("title", "开场"),
                    "chapter": card.get("chapter", "开场")}
            required: tuple[str, ...] = ()
            w: list[str] = []
            if mode == "llm":
                if not instruction.strip():
                    raise RuntimeError("LLM 模式需要提供修改要求（instruction）")
                new_text, w = _llm_edit("card", meta, old_text, instruction, facts, links, required)
            else:
                new_text = str(e.get("text") or "")
            final, w2 = _finalize_text(new_text, old_text, "card", meta, facts, required, force=force)
            changed = final != old_text
            if changed:
                card["narration"] = final
                cards_dirty = True
            results.append({
                "module": "card", "localIndex": 0, "cardKey": card_key, "keyPath": card_key,
                "kind": meta["kind"], "title": meta["title"], "mode": mode,
                "before": old_text, "after": final, "changed": changed, "warnings": w + w2,
            })
            continue

        if module not in MODULES:
            raise RuntimeError(f"未知模块: {module}")
        script = scripts.get(module)
        if not script:
            raise RuntimeError(f"缺少模块脚本: {module_data_dir(module, date) / 'script.json'}")
        slots = rw.iter_slots(script)
        if local_index < 0 or local_index >= len(slots):
            raise RuntimeError(f"{module} 段序号越界: {local_index}（共 {len(slots)} 段）")
        kp, old_text, meta = slots[local_index]
        required = rw.required_triggers(date, module, meta["kind"])
        w = []
        if mode == "llm":
            if not instruction.strip():
                raise RuntimeError("LLM 模式需要提供修改要求（instruction）")
            new_text, w = _llm_edit(module, meta, old_text, instruction, facts, links, required)
        else:
            new_text = str(e.get("text") or "")
        final, w2 = _finalize_text(new_text, old_text, module, meta, facts, required, force=force)
        changed = final != old_text
        if changed:
            rw.set_slot(script, kp, final)
            dirty_modules.add(module)
        results.append({
            "module": module, "localIndex": local_index, "keyPath": kp,
            "kind": meta.get("kind", ""), "title": meta.get("title", ""), "mode": mode,
            "before": old_text, "after": final, "changed": changed, "warnings": w + w2,
        })

    for r in results:
        all_warnings.extend(r.get("warnings") or [])
    if not any(r["changed"] for r in results):
        raise RuntimeError("所有选中段落的解说词均未变化，无需重跑")

    # 写回脚本 + 同步模块 audio_manifest（仅改动段失效）
    for m in sorted(dirty_modules):
        write_json(module_data_dir(m, date) / "script.json", scripts[m])
        slots = rw.iter_slots(scripts[m])
        texts = [t for _, t, _ in slots]
        mp = module_data_dir(m, date) / "audio_manifest.json"
        manifest = read_json(mp)
        if manifest:
            for seg in manifest.get("segments") or []:
                idx = seg.get("index")
                if idx is None or idx >= len(texts):
                    continue
                if seg.get("narration") != texts[idx]:
                    seg["narration"] = texts[idx]
                    seg["cues"] = []
                    seg["text_hash"] = ""
                    seg["audio_file"] = ""
                    seg["audio_rel"] = ""
                    seg["duration_sec"] = 0
                    seg["audio_frames"] = 0
            write_json(mp, manifest)
    if cards_dirty:
        write_json(cards_path, cards_doc)

    # TTS（段级复用，仅改动段重新生成）+ 合并 audio_manifest
    _run([PY, "-X", "utf8", "scripts/build_audio.py", "--date", date])

    # 仅改动模块重跑模块 build_timeline
    if dirty_modules:
        import modules_runner
        for m in sorted(dirty_modules):
            modules_runner.timeline_module(m, date)

    # 重装配 combined（未改模块复用旧 props 反推）
    import build_timeline as bt
    override = {}
    for m in MODULES:
        if m in dirty_modules:
            p = read_json(module_public_dir(m, date) / "video_props.json")
            if not p:
                raise RuntimeError(f"模块 video_props 缺失: {module_public_dir(m, date) / 'video_props.json'}")
            override[m] = p
        else:
            override[m] = bt.module_props_from_combined(old_props, m, date)
    new_props = bt.build(date, module_props_override=override)

    # 文字版（确定性，重算很快）+ 校验
    validation: dict = {}
    _run([PY, "-X", "utf8", "scripts/build_article.py", "--date", date])
    for name, cmd in (
        ("article_check", [PY, "-X", "utf8", "scripts/article_check.py", "--date", date]),
        ("consistency", [PY, "-X", "utf8", "scripts/consistency.py", "--date", date]),
        ("voice_gate", [PY, "-X", "utf8", "scripts/voice_gate.py", "--date", date, "--no-llm"]),
    ):
        rc, tail = _run(cmd, check=False)
        validation[name] = {"rc": rc, "tail": tail[-600:] if rc != 0 else ""}
        if rc != 0:
            msg = f"校验未通过: {name}（rc={rc}）"
            if force:
                all_warnings.append(msg + "（force 已放行）")
            else:
                raise RuntimeError(msg + "\n" + tail[-800:])

    # clip 计划：只有签名变化的 clip 需要重渲染
    new_plan = build_clip_plan(new_props)
    old_manifest = read_json(old_manifest_path) if old_manifest_path and Path(old_manifest_path).exists() else None
    plan = compute_plan(new_plan, old_manifest)
    plan_path = data_dir(date) / "edit_plan.json"
    write_json(plan_path, plan)
    if not plan["to_render"]:
        raise RuntimeError("修改后成片内容无变化（所有 clip 签名一致），无需重跑")

    report = {
        "date": date,
        "editId": edit_id,
        "generatedAt": now_iso(),
        "actor": edit.get("actor", "admin"),
        "force": force,
        "instruction": edit.get("instruction", ""),
        "status": "ok",
        "edits": results,
        "changedModules": sorted(dirty_modules),
        "cardsChanged": cards_dirty,
        "renderedClips": plan["to_render"],
        "reusedClips": plan["reused"],
        "validation": validation,
        "warnings": all_warnings,
    }
    write_json(data_dir(date) / "edit_report.json", report)

    if edit_id and not no_upload:
        try:
            import work_store
            work_store.upload_json(work_store.edit_report_key(date, edit_id), report)
        except Exception as e:  # noqa: BLE001
            print(f"[apply_edit] 警告：上传 edit_report 失败: {e}", flush=True)

    matrix = {"include": [{"job": cid} for cid in plan["to_render"]]}
    _write_github_output({
        "date": date,
        "edit_mode": "true",
        "clips_matrix": json.dumps(matrix, ensure_ascii=False, separators=(",", ":")),
        "clips_count": str(len(plan["to_render"])),
    })
    print(f"[apply_edit] 完成：改 {sum(1 for r in results if r['changed'])} 段；"
          f"重渲染 {len(plan['to_render'])} 个 clip（{plan['to_render']}），"
          f"复用 {len(plan['reused'])} 个 clip", flush=True)
    return report


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser(description="片段修改重跑")
    ap.add_argument("--date", required=True)
    ap.add_argument("--edit", required=True, help="编辑请求 JSON 路径")
    ap.add_argument("--edit-id", default="", help="编辑 ID（用于报告回传 R2）")
    ap.add_argument("--old-manifest", default="", help="旧 clip manifest 路径（复用判定）")
    ap.add_argument("--no-upload", action="store_true", help="不回传 edit_report 到 R2")
    args = ap.parse_args()
    date = normalize_date(args.date)
    edit = read_json(args.edit)
    if not isinstance(edit, dict):
        raise SystemExit(f"编辑请求无法解析: {args.edit}")
    edit_id = args.edit_id or str(edit.get("editId") or "")
    try:
        apply(date, edit, edit_id=edit_id, old_manifest_path=args.old_manifest,
              no_upload=args.no_upload)
    except Exception as e:  # noqa: BLE001
        print(f"[apply_edit] 失败：{e}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
