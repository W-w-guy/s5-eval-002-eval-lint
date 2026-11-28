# -*- coding: utf-8 -*-
"""扫描仓库里是否出现真实个人信息。

本包按业务需要含大量虚构文本，所以判据不是「扫到几个数字」，
而是：邮箱域名是否全部落在保留域、是否出现手机号/身份证/银行卡形态。
"""
import os, re, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RE_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")
RE_MOBILE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
RE_IDCARD = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
RE_CARD = re.compile(r"(?<!\d)\d{16,19}(?!\d)")
ALLOWED = (".invalid", ".example", ".test", "example.com", "example.org")
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".pgdata", ".verify.lock"}


def main():
    bad, emails, mobiles, ids, cards = [], set(), 0, 0, 0
    n = 0
    for root, dirs, files in os.walk(HERE):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if not f.endswith((".py", ".md", ".json", ".jsonl", ".txt", ".ini",
                               ".mako", ".yaml", ".yml")):
                continue
            n += 1
            p = os.path.join(root, f)
            rel = os.path.relpath(p, HERE).replace(os.sep, "/")
            t = open(p, encoding="utf-8", errors="replace").read()
            for m in RE_EMAIL.finditer(t):
                dom = m.group(1).lower()
                emails.add(dom)
                if not any(dom == s or dom.endswith(s) for s in ALLOWED):
                    bad.append(("非保留域邮箱", rel, m.group()[:40]))
            for rx, label in ((RE_MOBILE, "手机号"), (RE_IDCARD, "身份证"), (RE_CARD, "银行卡")):
                for m in rx.finditer(t):
                    if label == "手机号":
                        mobiles += 1
                    elif label == "身份证":
                        ids += 1
                    else:
                        cards += 1
                    bad.append((label, rel, m.group()[:30]))
    print("scanned=%d files, 邮箱域=%d 种, 手机号=%d 个, 身份证=%d 个, 银行卡=%d 个"
          % (n, len(emails), mobiles, ids, cards))
    if emails:
        print("邮箱域清单:", sorted(emails))
    print("问题:", bad if bad else "无")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
