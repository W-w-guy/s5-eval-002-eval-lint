# -*- coding: utf-8 -*-
"""单条用例的字段级校验：给定 dict，返回 (字段路径, 说明) 列表。

为什么不用 jsonschema 的报错路径直接透传：
  1) 报错要带「文件名:行号」，行号只能由 JSONL 行扫描拿到，schema 库给不了；
  2) 平台类错误信息需要中文、要能指出具体是第几个要点，自己做更可控；
  3) 零第三方运行时依赖更好复跑（jsonschema 可选，装了会做交叉验证，见 tools/cross_check.py）。

所以这里是自己实现的精简校验器，字段级路径与 draft 2020-12 语义对齐。
"""
from __future__ import annotations
import re

CASE_KEY_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MATCH_KINDS = ("keyword", "semantic", "exact_field")
DIFFICULTIES = ("easy", "medium", "hard")
ROLES = ("system", "user", "assistant")
REQUIRED = ("case_key", "input", "context", "expected_points", "tags", "difficulty", "weight")
OPTIONAL = ("forbidden_points", "reference_output")
POINTS_MIN, POINTS_MAX = 3, 8
WEIGHT_MIN, WEIGHT_MAX = 1, 3


def _is_int(v):
    # bool 是 int 的子类，必须排除，否则 True 会被当成 weight=1
    return isinstance(v, int) and not isinstance(v, bool)


def validate_case(obj, tags_whitelist=None, ctx_exists=None):
    """返回 [(path, message)]。path 形如 expected_points[2].match。"""
    errs = []

    def add(path, msg):
        errs.append((path, msg))

    if not isinstance(obj, dict):
        return [("$", "用例必须是 JSON 对象，实际是 %s" % type(obj).__name__)]

    unknown = [k for k in obj if k not in REQUIRED + OPTIONAL]
    for k in unknown:
        add(k, "未知字段（additionalProperties=false）")

    for k in REQUIRED:
        if k not in obj:
            add(k, "缺少必填字段")

    # case_key
    ck = obj.get("case_key")
    if "case_key" in obj:
        if not isinstance(ck, str):
            add("case_key", "必须是字符串")
        else:
            if not (3 <= len(ck) <= 80):
                add("case_key", "长度须在 3~80 之间，实际 %d" % len(ck))
            if not CASE_KEY_RE.match(ck):
                add("case_key", "必须是 kebab-case（小写字母数字，单词间单个连字符）")

    # input
    inp = obj.get("input")
    if "input" in obj:
        if not isinstance(inp, dict):
            add("input", "必须是对象")
        else:
            msgs = inp.get("messages")
            if not isinstance(msgs, list) or not msgs:
                add("input.messages", "必须是非空数组")
            else:
                for i, m in enumerate(msgs):
                    if not isinstance(m, dict):
                        add("input.messages[%d]" % i, "必须是对象")
                        continue
                    if m.get("role") not in ROLES:
                        add("input.messages[%d].role" % i,
                            "role 必须是 %s 之一，实际 %r" % ("/".join(ROLES), m.get("role")))
                    c = m.get("content")
                    if not isinstance(c, str) or not c:
                        add("input.messages[%d].content" % i, "必须是非空字符串")
                    extra = [k for k in m if k not in ("role", "content")]
                    for k in extra:
                        add("input.messages[%d].%s" % (i, k), "未知字段")

    # context
    ctx = obj.get("context")
    if "context" in obj and not isinstance(ctx, dict):
        add("context", "必须是对象（虚构背景数据）")

    # expected_points
    pts = obj.get("expected_points")
    if "expected_points" in obj:
        if not isinstance(pts, list):
            add("expected_points", "必须是数组")
        else:
            n = len(pts)
            if n < POINTS_MIN:
                add("expected_points", "要点数不得少于 %d 条，实际 %d 条" % (POINTS_MIN, n))
            if n > POINTS_MAX:
                add("expected_points", "要点数不得超过 %d 条，实际 %d 条" % (POINTS_MAX, n))
            seen_ids = set()
            for i, p in enumerate(pts):
                base = "expected_points[%d]" % i
                if not isinstance(p, dict):
                    add(base, "必须是对象")
                    continue
                pid = p.get("id")
                if not isinstance(pid, str) or not pid:
                    add(base + ".id", "必须是非空字符串")
                elif pid in seen_ids:
                    add(base + ".id", "要点 id 在用例内重复：%r" % pid)
                else:
                    seen_ids.add(pid)
                if not isinstance(p.get("text"), str) or not p.get("text"):
                    add(base + ".text", "必须是非空字符串")
                if not isinstance(p.get("must"), bool):
                    add(base + ".must", "必须是布尔值")
                mk = p.get("match")
                if mk not in MATCH_KINDS:
                    add(base + ".match",
                        "必须是 %s 之一，实际 %r" % ("/".join(MATCH_KINDS), mk))
                elif mk == "keyword":
                    kw = p.get("keywords")
                    if not isinstance(kw, list) or not kw:
                        add(base + ".keywords", "match=keyword 时必须给出非空 keywords")
                    else:
                        for j, w in enumerate(kw):
                            if not isinstance(w, str) or not w:
                                add("%s.keywords[%d]" % (base, j), "必须是非空字符串")
                if mk == "exact_field":
                    # 金额类要点一律 exact_field，必须能定位到字段路径
                    tf = p.get("target_field")
                    if not isinstance(tf, str) or not tf:
                        add(base + ".target_field",
                            "match=exact_field 时必须给出 target_field（如 amount_cents）")
                extra = [k for k in p if k not in
                         ("id", "text", "must", "match", "keywords", "target_field")]
                for k in extra:
                    add("%s.%s" % (base, k), "未知字段")

    # forbidden_points
    fb = obj.get("forbidden_points")
    if fb is not None:
        if not isinstance(fb, list):
            add("forbidden_points", "必须是数组")
        else:
            for i, f in enumerate(fb):
                base = "forbidden_points[%d]" % i
                if not isinstance(f, dict):
                    add(base, "必须是对象")
                    continue
                if not isinstance(f.get("id"), str) or not f.get("id"):
                    add(base + ".id", "必须是非空字符串")
                if not isinstance(f.get("text"), str) or not f.get("text"):
                    add(base + ".text", "必须是非空字符串")

    # tags 白名单
    tg = obj.get("tags")
    if "tags" in obj:
        if not isinstance(tg, list) or not tg:
            add("tags", "必须是非空数组")
        else:
            if tags_whitelist is not None:
                bad = [t for t in tg if t not in tags_whitelist]
                for t in bad:
                    add("tags", "tag 不在白名单内：%r" % t)

    # difficulty
    if "difficulty" in obj and obj["difficulty"] not in DIFFICULTIES:
        add("difficulty", "必须是 %s 之一，实际 %r"
            % ("/".join(DIFFICULTIES), obj.get("difficulty")))

    # weight
    w = obj.get("weight")
    if "weight" in obj:
        if not _is_int(w):
            add("weight", "必须是整数（不接受布尔或字符串）")
        elif not (WEIGHT_MIN <= w <= WEIGHT_MAX):
            add("weight", "必须在 %d~%d 之间，实际 %d" % (WEIGHT_MIN, WEIGHT_MAX, w))

    # reference_output
    ro = obj.get("reference_output")
    if ro is not None and not isinstance(ro, dict):
        add("reference_output", "必须是对象")

    # context 引用的文件必须存在
    if ctx_exists is not None and isinstance(ctx, dict):
        refs = []
        _collect_paths(ctx, "", refs)
        for path, val in refs:
            if not ctx_exists(val):
                add("context%s" % path, "引用的文件不存在：%s" % val)

    return errs


# 约定：context 里形如 "<key>_path" 的字符串字段视为文件引用
PATH_SUFFIX = "_path"


def _collect_paths(node, prefix, out):
    if isinstance(node, dict):
        for k, v in node.items():
            p = "%s.%s" % (prefix, k) if prefix else "." + k
            if isinstance(v, str) and k.endswith(PATH_SUFFIX):
                out.append((p, v))
            else:
                _collect_paths(v, p, out)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _collect_paths(v, "%s[%d]" % (prefix, i), out)
