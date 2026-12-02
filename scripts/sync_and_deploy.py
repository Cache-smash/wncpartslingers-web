# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx>=0.27"]
# ///
"""One-command build, JSON-LD audit, gh-pages deploy, and IndexNow ping for wncpartslingers.com."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(r"D:\partslingers-web")
DIST_DIR = REPO_ROOT / "dist"
TMP_WORKTREE = Path(r"D:\agy-scratch\tmp-gh-pages")


def run(cmd: list[str], cwd: Path = REPO_ROOT, allow_robocopy: bool = False) -> None:
    print(f"> {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(cwd))
    if allow_robocopy and proc.returncode <= 7:
        return
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}")


def validate_dist() -> None:
    if not (DIST_DIR / "sitemap-index.xml").exists():
        raise RuntimeError("Missing dist/sitemap-index.xml")
    if not (DIST_DIR / "rss.xml").exists():
        raise RuntimeError("Missing dist/rss.xml")
    sample_pages = [
        DIST_DIR / "index.html",
        DIST_DIR / "about" / "index.html",
        DIST_DIR / "contact" / "index.html",
        DIST_DIR / "brands" / "index.html",
        DIST_DIR / "categories" / "index.html",
    ]
    pdp_dirs = sorted((DIST_DIR / "parts").iterdir())[:15]
    sample_pages.extend(d / "index.html" for d in pdp_dirs if d.is_dir())

    ld_re = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.DOTALL)
    for page in sample_pages:
        raw = page.read_text(encoding="utf-8")
        blocks = ld_re.findall(raw)
        if not blocks:
            raise RuntimeError(f"No JSON-LD found in {page}")
        for blk in blocks:
            json.loads(blk)
    print(f"Validated JSON-LD across {len(sample_pages)} built pages.")


def deploy_gh_pages() -> None:
    if TMP_WORKTREE.exists():
        run(["git", "-C", str(REPO_ROOT), "worktree", "remove", "--force", str(TMP_WORKTREE)])
    run(["git", "-C", str(REPO_ROOT), "worktree", "add", str(TMP_WORKTREE), "gh-pages"])
    try:
        run(
            ["robocopy", str(DIST_DIR), str(TMP_WORKTREE), "/MIR", "/XF", ".git", "/XD", ".git", "/NFL", "/NDL", "/NJH", "/NJS"],
            allow_robocopy=True,
        )
        run(["git", "-C", str(TMP_WORKTREE), "add", "-A"])
        diff_proc = subprocess.run(["git", "-C", str(TMP_WORKTREE), "diff", "--cached", "--quiet"])
        if diff_proc.returncode == 0:
            print("No changes to deploy on gh-pages.")
            return
        run(["git", "-C", str(TMP_WORKTREE), "commit", "-m", "Deploy updated storefront build"])
        run(["git", "-C", str(TMP_WORKTREE), "push", "origin", "gh-pages"])
    finally:
        run(["git", "-C", str(REPO_ROOT), "worktree", "remove", "--force", str(TMP_WORKTREE)])


def main() -> int:
    parser = argparse.ArgumentParser(description="Build, validate, deploy, and ping IndexNow.")
    parser.add_argument("--sync-ebay", action="store_true", help="Refresh active_ebay_items.json & catalog.tsv via Doppler")
    parser.add_argument("--skip-deploy", action="store_true")
    parser.add_argument("--skip-indexnow", action="store_true")
    args = parser.parse_args()

    if args.sync_ebay:
        run(["doppler", "run", "--", "uv", "run", str(REPO_ROOT / "scripts" / "build_pinterest_feed.py")])

    run(["pnpm", "run", "build"])
    validate_dist()

    if not args.skip_deploy:
        deploy_gh_pages()

    if not args.skip_indexnow:
        run(["uv", "run", str(REPO_ROOT / "scripts" / "ping_indexnow.py")])

    return 0


if __name__ == "__main__":
    sys.exit(main())
