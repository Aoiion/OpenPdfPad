"""多平台迭代与发布编排：支持单独迭代 Windows / macOS，或同时发布双平台安装包。

用法示例：
    python scripts/release.py bump 0.5.0                 # 同步升级双平台版本号
    python scripts/release.py build --platform macos     # 只构建当前系统的 macOS 包
    python scripts/release.py publish --platform macos   # 只发 macOS，自动复用远端 Windows 资产
    python scripts/release.py publish --platform all     # 确保 Release 同时含双平台安装包
    python scripts/release.py status                     # 查看版本与远端 Release 资产

跨机器同时打包可直接推送 vX.Y.Z 标签，由 .github/workflows/build-release.yml 自动构建双平台。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "Aoiion/OpenPdfPad"
API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"
VERSION_FILE = ROOT / "app" / "__init__.py"
WIN_INSTALL_FILE = ROOT / "installer" / "win_install.py"

PLATFORM_ASSETS = {
    "windows": ("OpenPdfPad-Setup.exe", "OpenPdfPad.exe"),
    "macos": ("OpenPdfPad.pkg", "OpenPdfPad.dmg"),
}
PLATFORM_BUILDS = {
    "windows": ("scripts/make_icon.py", "scripts/build_windows.py", "scripts/build_installer.py"),
    "macos": ("scripts/make_icns.py", "scripts/build_macos.py"),
}


def current_platform() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    raise SystemExit("仅支持 Windows 与 macOS 构建")


def app_version() -> str:
    text = VERSION_FILE.read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not match:
        raise SystemExit("无法从 app/__init__.py 读取版本号")
    return match.group(1)


def git_token() -> str:
    env = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if env:
        return env.strip()
    try:
        out = subprocess.check_output(
            ["git", "credential", "fill"],
            input=b"protocol=https\nhost=github.com\n\n",
            cwd=ROOT,
            stderr=subprocess.DEVNULL,
        ).decode("utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit("未找到 GitHub 凭据，请设置 GITHUB_TOKEN 或先执行 git push 缓存凭据") from exc
    for line in out.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("GitHub 凭据中没有 password（PAT），请更新本机凭据")


def api_json(method: str, path: str, token: str, payload: dict | None = None) -> dict | list:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "OpenPdfPad-release-script",
    }
    req = urllib.request.Request(f"{API}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"GitHub API {method} {path} 失败：{exc.code} {exc.reason}") from exc


def download_asset(url: str, target: Path, token: str, expected: dict | None = None) -> None:
    """用 curl 下载并校验大小/摘要，避免大文件传输被中途截断而静默损坏。"""
    expected_size = (expected or {}).get("size")
    expected_digest = (expected or {}).get("digest", "").split(":", 1)[-1]
    headers = ["-H", "Accept: application/octet-stream"]
    # 浏览器直链走 CDN，不携带令牌，避免重定向到对象存储时被拒绝或泄露凭据
    if url.startswith(API + "/"):
        headers.extend(["-H", f"Authorization: Bearer {token}"])
    for attempt in range(4):
        result = subprocess.run(
            [
                "curl", "-fLsS", "--retry", "2", "--retry-delay", "2",
                "--max-time", "900", "--speed-time", "30", "--speed-limit", "10000",
                *headers,
                "-o", str(target), url,
            ],
            check=False,
        )
        size_ok = result.returncode == 0 and (expected_size is None or target.stat().st_size == expected_size)
        digest_ok = size_ok and (not expected_digest or sha256(target) == expected_digest)
        if size_ok and digest_ok:
            return
        print("download verification failed, retrying", attempt + 1, flush=True)
    raise SystemExit(f"下载校验失败：{target.name}")


def upload_asset(release_id: int, source: Path, name: str, token: str) -> dict:
    url = f"{UPLOADS}/repos/{REPO}/releases/{release_id}/assets?name={urllib.parse.quote(name)}"
    out = subprocess.check_output(
        [
            "curl", "-fLsS", "--retry", "2", "--retry-delay", "2",
            "-X", "POST",
            "-H", f"Authorization: Bearer {token}",
            "-H", "Accept: application/vnd.github+json",
            "-H", "Content-Type: application/octet-stream",
            "--data-binary", f"@{source}",
            url,
        ]
    )
    data = json.loads(out)
    if data.get("size") != source.stat().st_size:
        raise SystemExit(f"上传大小不一致：{name} 本地 {source.stat().st_size} 远端 {data.get('size')}")
    return data


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def version_bump(version: str) -> int:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit("版本号格式应为 X.Y.Z，例如 0.5.0")
    for path, pattern in (
        (VERSION_FILE, r'(__version__\s*=\s*")[^"]+(")'),
        (WIN_INSTALL_FILE, r'(APP_VERSION\s*=\s*")[^"]+(")'),
    ):
        text = path.read_text(encoding="utf-8")
        new_text, count = re.subn(pattern, lambda m: m.group(1) + version + m.group(2), text, count=1)
        if count != 1:
            raise SystemExit(f"未能在 {path} 找到版本号定义")
        path.write_text(new_text, encoding="utf-8")
        print("updated:", path, "->", version)
    return 0


def release_dir(version: str, platform: str) -> Path:
    return ROOT / "dist" / "releases" / f"v{version}" / platform


def manifest_path(version: str, platform: str) -> Path:
    return release_dir(version, platform) / "manifest.json"


def run_step(cmd: list[str]) -> None:
    print("RUN:", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def build_platform(version: str, platform: str, skip_tests: bool) -> int:
    if platform != current_platform():
        print(
            f"跳过 {platform}：当前系统为 {current_platform()}，需在对应系统构建或推送标签触发 GitHub Actions"
        )
        return 0
    if not skip_tests:
        run_step([sys.executable, "-m", "pytest", "-q", "--basetemp=.pytest_tmp"])
    for script in PLATFORM_BUILDS[platform]:
        run_step([sys.executable, str(ROOT / script)])

    out = release_dir(version, platform)
    out.mkdir(parents=True, exist_ok=True)
    assets = []
    for name in PLATFORM_ASSETS[platform]:
        src = ROOT / "dist" / name
        if not src.is_file():
            raise SystemExit(f"构建产物缺失：{src}")
        dst = out / name
        shutil.copy2(src, dst)
        assets.append({"name": name, "size": dst.stat().st_size, "sha256": sha256(dst)})
    commit = subprocess.check_output(
        ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True
    ).strip() if (ROOT / ".git").exists() else "unknown"
    manifest = {
        "version": version,
        "platform": platform,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "commit": commit,
        "assets": assets,
    }
    manifest_path(version, platform).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for asset in assets:
        print("BUILT:", out / asset["name"], asset["size"], "bytes")
    return 0


def get_release(token: str, tag: str | None = None) -> dict | None:
    path = f"/repos/{REPO}/releases/latest" if tag is None else f"/repos/{REPO}/releases/tags/{tag}"
    try:
        return api_json("GET", path, token)  # type: ignore[return-value]
    except SystemExit as exc:
        if "404" in str(exc) and tag is not None:
            return None
        raise


def platform_of_asset(name: str) -> str | None:
    for platform, names in PLATFORM_ASSETS.items():
        if name in names:
            return platform
    return None


def find_reusable_asset(token: str, name: str, skip_tag: str | None) -> tuple[str, dict] | None:
    """在最近若干次 Release 中查找可复用的同名资产。"""
    releases = api_json("GET", f"/repos/{REPO}/releases?per_page=8", token)
    assert isinstance(releases, list)
    for item in releases:
        if skip_tag and item.get("tag_name") == skip_tag:
            continue
        for asset in item.get("assets", []):
            if asset["name"] == name:
                return (item["tag_name"], asset)
    return None


def publish(
    version: str, platforms: list[str], tag: str | None, dry_run: bool,
    allow_partial: bool = False,
) -> int:
    token = git_token()
    tag = tag or f"v{version}"
    release = get_release(token, tag)
    existing = {a["name"]: a for a in (release or {}).get("assets", [])}
    # 默认每个 Release 始终包含双平台全部安装包：本次迭代的平台用本地构建，
    # 未在本机构建的另一端自动从最近 Release 复用，避免发布页缺包。
    # 网络受限时可用 --allow-partial 先发布本平台资产，稍后再补齐另一端。
    scope = platforms if allow_partial else ("windows", "macos")
    wanted = {name for platform in scope for name in PLATFORM_ASSETS[platform]}
    to_upload: list[tuple[str, Path]] = []
    tmp_dir = tempfile.TemporaryDirectory(prefix="oppdf_reuse_")
    try:
        for name in sorted(wanted):
            if name in existing:
                print("KEEP (already on release):", name)
                continue
            platform = platform_of_asset(name)
            assert platform is not None
            local = release_dir(version, platform) / name
            if local.is_file():
                print("LOCAL:", local, local.stat().st_size, "bytes")
                to_upload.append((name, local))
                continue
            # 未在本机构建的另一端：从最近 Release 中复用已验证资产
            found = find_reusable_asset(token, name, tag)
            if found is None:
                print("MISSING:", name, "（本地无构建且远端无可复用资产）")
                continue
            prev_tag, prev = found
            print("REUSE from", prev_tag, ":", name, prev["size"], "bytes")
            cached = Path(tmp_dir.name) / name
            download_asset(prev.get("browser_download_url") or prev["url"], cached, token, prev)
            to_upload.append((name, cached))

        if not dry_run and to_upload:
            if release is None:
                body = (
                    f"## OpenPdfPad {tag}\n\n"
                    "开源、无授权弹窗的轻量 PDF 编辑器（Windows 11 / macOS）。\n"
                )
                release = api_json(
                    "POST",
                    f"/repos/{REPO}/releases",
                    token,
                    {"tag_name": tag, "target_commitish": "main", "name": f"OpenPdfPad {tag}", "body": body},
                )  # type: ignore[assignment]
                existing = {}
            for name, source in to_upload:
                uploaded = upload_asset(release["id"], source, name, token)
                existing[name] = uploaded
                print("UPLOADED:", uploaded["name"], uploaded["size"], "bytes")
    finally:
        tmp_dir.cleanup()

    final = sorted(existing) if release else []
    print("RELEASE:", f"https://github.com/{REPO}/releases/tag/{tag}")
    print("ASSETS:", final)
    missing = sorted(wanted - set(final))
    if missing:
        raise SystemExit(f"发布不完整，缺少资产：{missing}")
    return 0


def status() -> int:
    print("version:", app_version())
    print("current platform:", current_platform())
    for platform in ("windows", "macos"):
        manifest = manifest_path(app_version(), platform)
        if manifest.is_file():
            data = json.loads(manifest.read_text(encoding="utf-8"))
            print(f"local {platform}:", [a["name"] for a in data["assets"]], "commit", data["commit"])
        else:
            print(f"local {platform}: (未构建)")
    token = git_token()
    latest = get_release(token)
    if latest:
        print("latest release:", latest["tag_name"], [a["name"] for a in latest["assets"]])
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="OpenPdfPad 多平台构建与发布")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bump = sub.add_parser("bump", help="同步升级双平台版本号")
    p_bump.add_argument("version", help="新版本号，如 0.5.0")

    p_build = sub.add_parser("build", help="构建当前系统对应的平台产物")
    p_build.add_argument("--platform", choices=("windows", "macos", "all"), default="auto")
    p_build.add_argument("--skip-tests", action="store_true")

    p_pub = sub.add_parser("publish", help="创建/更新 Release 并上传或复用安装包")
    p_pub.add_argument("--platform", choices=("windows", "macos", "all"), default="all")
    p_pub.add_argument("--tag", help="Release 标签，默认 v<当前版本>")
    p_pub.add_argument("--allow-partial", action="store_true", help="网络受限时仅发布所选平台资产")
    p_pub.add_argument("--dry-run", action="store_true")

    sub.add_parser("status", help="查看版本、本地构建与远端 Release")
    args = parser.parse_args()

    if args.cmd == "bump":
        return version_bump(args.version)
    version = app_version()
    if args.cmd == "build":
        target = current_platform() if args.platform == "auto" or args.platform == "all" else args.platform
        return build_platform(version, target, args.skip_tests)
    if args.cmd == "publish":
        platforms = ["windows", "macos"] if args.platform == "all" else [args.platform]
        return publish(version, platforms, args.tag, args.dry_run, args.allow_partial)
    if args.cmd == "status":
        return status()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
