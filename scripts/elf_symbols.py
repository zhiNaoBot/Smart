#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 APK 里的 native 库抽出来，读它的导出/导入符号表（不依赖 frida，绝对可靠）。

为什么要这一步：动态 hook 要知道「哪个函数叫什么」。符号表在 .so 里就有，
直接从包里读出来，比在设备上问 frida 稳得多。

用法: elf_symbols.py <apk> [输出目录]
输出: out/native_symbols.json
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zipfile

OUT = "out/native_symbols.json"

# 卡密/授权/校验相关的常见符号关键词（有命中的就是 hook 的首选目标）
HOT = (
    "check", "verify", "valid", "license", "licence", "auth", "vip", "pro",
    "card", "key", "sign", "crypt", "decrypt", "encrypt", "jni", "native",
    "init", "load", "hook", "debug", "root", "emu", "expire", "time", "serial",
    "machine", "device", "reg", "activate", "token", "pay", "order",
)


def parse_elf_exports(path: str) -> dict:
    """极简 ELF 解析：读 .dynsym + .dynstr，拿动态导出符号（不需要 readelf）。"""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"\x7fELF":
        return {"error": "不是 ELF"}
    is64 = data[4] == 2
    endian = "<" if data[5] == 1 else ">"
    if is64:
        e_shoff, = struct.unpack_from(endian + "Q", data, 0x28)
        e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(endian + "HHH", data, 0x3A)
        sh_fmt = endian + "IIQQQQIIQQ"
    else:
        e_shoff, = struct.unpack_from(endian + "I", data, 0x20)
        e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(endian + "HHH", data, 0x2E)
        sh_fmt = endian + "IIIIIIIIII"

    secs = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        if off + struct.calcsize(sh_fmt) > len(data):
            break
        vals = struct.unpack_from(sh_fmt, data, off)
        if is64:
            name, typ, flags, addr, offset, size, link, info, align, entsize = vals
        else:
            name, typ, flags, addr, offset, size, link, info, align, entsize = vals
        secs.append({"name_off": name, "type": typ, "offset": offset, "size": size,
                     "link": link, "entsize": entsize})

    def sec_str(off: int) -> str:
        if not secs or e_shstrndx >= len(secs):
            return ""
        base = secs[e_shstrndx]["offset"]
        end = data.find(b"\x00", base + off)
        return data[base + off:end].decode("utf-8", "replace") if end > 0 else ""

    out: dict = {"exports": [], "imports": [], "sections": []}
    for s in secs:
        s["name"] = sec_str(s["name_off"])
        out["sections"].append(s["name"])

    def symtab(sec) -> list[str]:
        if sec["type"] not in (11, 2) or not sec["entsize"] or sec["link"] >= len(secs):
            return []
        strsec = secs[sec["link"]]
        names = []
        n = sec["size"] // sec["entsize"]
        for i in range(n):
            off = sec["offset"] + i * sec["entsize"]
            try:
                if is64:
                    st_name, st_info, st_other, st_shndx, st_value, st_size = struct.unpack_from(endian + "IBBHQQ", data, off)
                else:
                    st_name, st_value, st_size, st_info, st_other, st_shndx = struct.unpack_from(endian + "IIIBBH", data, off)
            except Exception:
                continue
            if not st_name or st_shndx == 0:
                continue
            so = strsec["offset"] + st_name
            e = data.find(b"\x00", so)
            if e < 0:
                continue
            nm = data[so:e].decode("utf-8", "replace")
            if nm:
                names.append(nm)
        return names

    for s in secs:
        if s["type"] == 11:      # SHT_DYNSYM
            out["exports"] = symtab(s)
        elif s["type"] == 2:     # SHT_SYMTAB
            out["imports"] = symtab(s)
    out["exports"] = sorted(set(out["exports"]))
    out["imports"] = sorted(set(out["imports"]) - set(out["exports"]))
    return out


def main() -> int:
    apk = sys.argv[1] if len(sys.argv) > 1 else ""
    outdir = sys.argv[2] if len(sys.argv) > 2 else "out/lib"
    os.makedirs(outdir, exist_ok=True)
    os.makedirs("out", exist_ok=True)
    if not os.path.isfile(apk):
        json.dump({"error": f"没有 {apk}"}, open(OUT, "w", encoding="utf-8"))
        return 0

    res: dict = {"apk": os.path.basename(apk), "libs": []}
    with zipfile.ZipFile(apk) as z:
        names = [n for n in z.namelist() if n.startswith("lib/") and n.endswith(".so")]
        for n in names:
            try:
                z.extract(n, outdir)
            except Exception as e:
                res["libs"].append({"path": n, "error": f"解压失败 {e}"})
                continue
            p = os.path.join(outdir, n)
            info = parse_elf_exports(p)
            exp = info.get("exports") or []
            hot = [x for x in exp if any(k in x.lower() for k in HOT)]
            java_native = [x for x in exp if x.startswith("Java_") or x.startswith("JNI_")]
            entry = {
                "path": n, "size": os.path.getsize(p),
                "export_count": len(exp),
                "java_native_methods": java_native[:80],
                "hot_symbols": hot[:80],
                "jni_onload": [x for x in exp if "JNI_OnLoad" in x or "JNI_OnUnload" in x],
                "sample": exp[:60],
            }
            # 有 readelf 就再交叉核对一遍（有的 .so 会加壳藏符号）
            if shutil.which("readelf"):
                try:
                    o = subprocess.run(["readelf", "-Ws", "--dyn-syms", p],
                                       capture_output=True, text=True, timeout=60).stdout
                    entry["readelf_dynsym_lines"] = o.count("\n")
                    entry["readelf_has_libmain"] = "libmain" in res.get("apk", "")
                except Exception:
                    pass
            res["libs"].append(entry)
    res["lib_count"] = len(res["libs"])
    res["结论"] = ("；".join(
        f"{os.path.basename(l['path'])}: {l.get('export_count', 0)} 个导出, "
        f"{len(l.get('java_native_methods') or [])} 个 JNI 方法, "
        f"{len(l.get('hot_symbols') or [])} 个可疑符号"
        for l in res["libs"])) or "包里没有 native 库（纯 Java 应用）"
    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({k: res[k] for k in ("lib_count", "结论")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
