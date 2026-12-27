#!/usr/bin/env python3
"""把官方 release APK 的运行环境并进 fork 构建出来的 APK。

fork 的 `flutter build apk` 只产出 Dart 与 Kotlin 的改动（classes.dex、libapp.so、
flutter_assets 的一部分）。proot 根文件系统、libtawcroot.so / libproot.so 这些由
tooling/build-apk.sh 的运行时步骤生成，不在仓库里，直接构建出来的包缺了它们，
装上去引擎起不来。

用法:
    fork_merge.py <官方.apk> <我们的.apk> <输出.apk>

我们的条目一律优先（那是改动所在），官方独有的条目按流式补进来；META-INF 里的
旧签名不复制，后面由 apksigner 重新签。
"""
import shutil
import sys
import zipfile

# Android 11+ 要求 resources.arsc 不压缩存放。
STORE = {"resources.arsc"}


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    official_path, ours_path, out_path = sys.argv[1:4]

    with zipfile.ZipFile(official_path) as official, zipfile.ZipFile(ours_path) as ours:
        ours_names = set(ours.namelist())
        added = 0
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as out:
            for info in ours.infolist():
                kind = zipfile.ZIP_STORED if info.filename in STORE else zipfile.ZIP_DEFLATED
                copy(out, ours, info, kind)
            for info in official.infolist():
                if info.filename in ours_names:
                    continue
                if info.filename.startswith("META-INF/"):
                    continue
                if info.is_dir():
                    continue
                kind = zipfile.ZIP_STORED if info.filename in STORE else zipfile.ZIP_DEFLATED
                copy(out, official, info, kind)
                added += 1
    print(f"fork_merge: 补进 {added} 个官方条目 -> {out_path}")
    return 0


def copy(out: zipfile.ZipFile, src: zipfile.ZipFile, info: zipfile.ZipInfo, kind: int) -> None:
    zinfo = zipfile.ZipInfo(info.filename, date_time=info.date_time)
    zinfo.compress_type = kind
    zinfo.external_attr = info.external_attr
    with src.open(info) as r, out.open(zinfo, "w") as w:
        shutil.copyfileobj(r, w, 1024 * 1024)


if __name__ == "__main__":
    raise SystemExit(main())
