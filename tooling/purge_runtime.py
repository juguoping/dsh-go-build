#!/usr/bin/env python3
"""把 dsh-purge 的破甲补丁 + 破甲提示词写进官方 APK 的 dsh-go runtime。

用法:
    purge_runtime.py <官方.apk> <输出.apk> [--prompt <prompt.md>] [--pkg <dsh-purge-community 目录>]

做四件事：
  1. 从 APK 的 assets/runtime/manifest.json 找 rootfs（schema 1）或 engine 层（schema 2）；
  2. 解开那个 tar.xz；
  3. 用 node tooling/purge_apply.mjs 给 opt/dsh/node_modules/@deepseek-ai 套破甲补丁，
     并把提示词写进 root/.agents/AGENTS.md；
  4. 重压 tar.xz，更新 manifest 里的 sha256 / bytes / uncompressedBytes，写回 APK。
"""
import argparse
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
ASSET_DIR = "assets/runtime/"


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tree_bytes(root: str) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            p = os.path.join(dirpath, name)
            if not os.path.islink(p):
                total += os.lstat(p).st_size
    return total


def unpack(xz_path: str, dest: str) -> None:
    os.makedirs(dest, exist_ok=True)
    subprocess.run(["tar", "-xJf", xz_path, "-C", dest], check=True)


def pack(root: str, out_xz: str) -> str:
    """先打 plain tar 再 xz，好算 tarBytes / tarSha256。"""
    tar_path = out_xz[:-3] + ".tar"
    subprocess.run(
        ["tar", "-cf", tar_path, "-C", root, "--numeric-owner", "--owner=0", "--group=0", "."],
        check=True,
    )
    with open(out_xz, "wb") as out:
        subprocess.run(["xz", "-6", "-T4", "-c", tar_path], check=True, stdout=out)
    return tar_path


def process_layer(zin: zipfile.ZipFile, member: str, args) -> dict:
    with tempfile.TemporaryDirectory(prefix="purge-rt-") as tmp:
        xz_in = os.path.join(tmp, "in.tar.xz")
        with zin.open(member) as src, open(xz_in, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
        root = os.path.join(tmp, "root")
        unpack(xz_in, root)
        uncompressed = tree_bytes(root)
        print(f"unpacked {member}: {uncompressed} bytes")

        env = dict(os.environ, DSH_HOME=os.path.join(root, "root/.dsh"))
        subprocess.run(
            ["node", str(HERE / "purge_apply.mjs"), root, args.pkg, args.prompt],
            check=True, env=env,
        )

        xz_out = os.path.join(tmp, "out.tar.xz")
        tar_out = pack(root, xz_out)
        raw = open(xz_out, "rb").read()
        info = {
            "raw": raw,
            "bytes": len(raw),
            "sha256": sha256_bytes(raw),
            "tar_bytes": os.path.getsize(tar_out),
            "tar_sha256": sha256_file(tar_out),
            "uncompressed": uncompressed,
        }
        print(f"repacked {member}: {info['bytes']} bytes")
        return info


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("apk_in")
    ap.add_argument("apk_out")
    ap.add_argument("--prompt", default=str(HERE / "purge_prompt.md"))
    ap.add_argument("--pkg", default="/tmp/purge/node_modules/dsh-purge-community")
    args = ap.parse_args()

    with zipfile.ZipFile(args.apk_in) as zin:
        manifest_name = next(n for n in zin.namelist() if n.endswith(ASSET_DIR + "manifest.json"))
        manifest = json.loads(zin.read(manifest_name))
        schema = manifest.get("schema", 1)
        if schema == 1:
            layer_assets = [manifest["rootfs"]]
        elif schema == 2:
            layer_assets = [manifest["layers"]["engine"]["asset"]]
        else:
            print("unknown runtime manifest schema", schema, file=sys.stderr)
            return 1

        replace: dict[str, bytes] = {}
        for asset in layer_assets:
            member = ASSET_DIR + asset
            if member not in zin.namelist():
                print("missing", member, file=sys.stderr)
                return 1
            info = process_layer(zin, member, args)
            replace[member] = info["raw"]
            if schema == 1:
                manifest["rootfsBytes"] = info["bytes"]
                manifest["rootfsSha256"] = info["sha256"]
                manifest["uncompressedBytes"] = info["uncompressed"]
            else:
                layer = manifest["layers"]["engine"]
                layer["bytes"] = info["bytes"]
                layer["sha256"] = info["sha256"]
                layer["tarBytes"] = info["tar_bytes"]
                layer["tarSha256"] = info["tar_sha256"]
                layer["uncompressedBytes"] = info["uncompressed"]

        with zipfile.ZipFile(args.apk_out, "w") as zout:
            for item in zin.infolist():
                name = item.filename
                if name in replace:
                    zout.writestr(item, replace[name])
                elif name == manifest_name:
                    data = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
                    zout.writestr(item, data)
                else:
                    with zin.open(item) as r, zout.open(item, "w") as w:
                        shutil.copyfileobj(r, w, 1 << 20)

    print("wrote", args.apk_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
