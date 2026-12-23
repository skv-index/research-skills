#!/usr/bin/env python3
"""gh_repo_research.py - deterministic helper for the github-research skill.

Stages (each reads/writes files, so PowerShell 5.1 never has to pass inline
JSON on the command line):

  merge     raw `gh search repos --json ...` exports -> candidates.json
  enrich    bounded `gh api` metadata for top candidates -> enrichment.json
  score     candidates + enrichment (+ notes.json manual points) -> ranked.json
  report    ranked.json (+ notes.json narrative) -> report.md
  template  starter notes.json for a ranked.json

Python 3.12 stdlib only. All file I/O is UTF-8.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import unicodedata
from collections import Counter
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any

SCHEMA_CANDIDATES = "github-research/candidates.v1"
SCHEMA_ENRICHMENT = "github-research/enrichment.v1"
SCHEMA_RANKED = "github-research/ranked.v1"

SEARCH_FIELDS = [
    "fullName", "stargazersCount", "forksCount", "watchersCount", "pushedAt",
    "updatedAt", "createdAt", "isArchived", "isFork", "language", "license",
    "description", "openIssuesCount", "homepage", "url", "defaultBranch",
    "size", "hasIssues", "hasDownloads",
]
SEARCH_FIELDS_CSV = ",".join(SEARCH_FIELDS)

DIMENSIONS = [
    ("adoption", "Adoption", 20),
    ("activity", "Activity & momentum", 20),
    ("community", "Community health", 15),
    ("maintenance", "Maintenance", 15),
    ("quality", "Documentation & engineering quality", 15),
    ("trust", "Trust & risk", 15),
]
DIM_KEYS = [k for k, _, _ in DIMENSIONS]
DIM_LABEL = {k: label for k, label, _ in DIMENSIONS}
DIM_MAX = {k: mx for k, _, mx in DIMENSIONS}
DEFAULT_DORMANT_DAYS = 540

RESOURCE_PATTERNS = [
    ("awesome", r"\bawesome\b|awesome-list"),
    ("curated-list", r"curated list|list of|collection of"),
    ("interview", r"\binterview\b"),
    ("roadmap", r"\broadmap\b"),
    ("cheatsheet", r"cheat ?sheet"),
    ("tutorial", r"\btutorials?\b"),
    ("course", r"\bcourses?\b"),
    ("free-programming", r"free-programming"),
    ("learning-resources", r"learning resources|resources to learn"),
    ("books", r"\bebooks?\b|\be-books?\b|free books|\bbooks\b"),
]

TEST_NAMES = {"test", "tests", "spec", "specs", "__tests__", "e2e", "testing"}
TEST_CONFIGS = {
    "pytest.ini", "tox.ini", "noxfile.py", "jest.config.js", "jest.config.ts",
    "jest.config.cjs", "jest.config.mjs", "vitest.config.ts", "vitest.config.js",
    "karma.conf.js", "phpunit.xml", "phpunit.xml.dist", ".rspec",
    "playwright.config.ts", "playwright.config.js", "cypress.config.ts",
    "cypress.config.js", "conftest.py",
}
TEST_SUFFIXES = (
    "_test.go", "_test.py", "_test.rs", "_test.rb", "_spec.rb", ".test.js",
    ".test.ts", ".test.tsx", ".test.jsx", ".spec.js", ".spec.ts", ".spec.tsx",
    ".test.py",
)
CI_ROOT = {
    ".gitlab-ci.yml", ".gitlab-ci.yaml", ".circleci", "azure-pipelines.yml",
    "jenkinsfile", ".travis.yml", "appveyor.yml", "bitbucket-pipelines.yml",
    ".drone.yml", ".woodpecker.yml", "buildkite.yml", ".buildkite",
}
DOC_DIRS = {"docs", "doc", "documentation"}

EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\u2B00-\u2BFF]")


# --------------------------------------------------------------------------
# small utilities
# --------------------------------------------------------------------------

def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def die(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(1)


def log(message: str) -> None:
    print(message, flush=True)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or isinstance(value, bool):
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def read_json(path: str | Path) -> Any:
    # Accept UTF-8 (with or without BOM) and UTF-16 with BOM: PowerShell 5.1
    # redirection (`gh ... > raw\q01.json`) writes UTF-16LE.
    raw = Path(path).read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return json.loads(raw.decode("utf-16"))
    return json.loads(raw.decode("utf-8-sig"))


def write_json(path: str | Path, data: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def write_text(path: str | Path, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    try:
        if len(text) == 10:
            return datetime.combine(date.fromisoformat(text), time.min, tzinfo=timezone.utc)
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def resolve_as_of(value: str | None) -> date:
    if value:
        try:
            return date.fromisoformat(value)
        except ValueError:
            die(f"invalid date for --as-of (want YYYY-MM-DD): {value}")
    return datetime.now(timezone.utc).date()


def as_of_datetime(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=timezone.utc)


def days_since(value: Any, ref: datetime) -> int | None:
    dt = parse_dt(value)
    if dt is None:
        return None
    return max(0, (ref - dt).days)


def clean_text(value: Any, limit: int | None = None) -> str:
    if value is None:
        text = ""
    else:
        text = str(value)
    text = EMOJI_RE.sub("", text)
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    for src, dst in (
        ("\u2014", "-"), ("\u2013", "-"), ("\u2018", "'"), ("\u2019", "'"),
        ("\u201c", '"'), ("\u201d", '"'), ("\u2026", "..."),
    ):
        text = text.replace(src, dst)
    # Prefer ASCII: fold accents/symbols/mojibake art to ASCII when that keeps
    # most of the text; keep CJK/Kana/Hangul descriptions intact.
    has_cjk = any(
        "\u3040" <= ch <= "\u30ff" or "\u3400" <= ch <= "\u9fff" or "\uac00" <= ch <= "\ud7af"
        for ch in text
    )
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    folded = re.sub(r"\s{2,}", " ", folded).strip()
    compact = len(re.sub(r"\s+", "", text))
    if folded and (not has_cjk or len(folded) >= 0.6 * compact):
        text = folded
    if limit and len(text) > limit:
        text = text[: limit - 3].rstrip() + "..."
    return text


def md_cell(value: Any, limit: int | None = None) -> str:
    return clean_text(value, limit).replace("|", "\\|")


def fmt_pts(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}"


def signed_pts(value: float) -> str:
    if abs(value) < 0.005:
        return "0.0"
    return f"{value:+.1f}"


def detect_resource_like(name: str, description: str) -> str:
    name_l = (name or "").lower()
    desc_l = (description or "").lower()
    for label, pattern in RESOURCE_PATTERNS:
        if label == "awesome":
            if re.search(pattern, name_l) or re.search(r"awesome[- ]list", desc_l):
                return label
        elif re.search(pattern, name_l) or re.search(pattern, desc_l):
            return label
    return ""


# --------------------------------------------------------------------------
# merge
# --------------------------------------------------------------------------

def normalize_search_item(item: dict, source: str, ref: datetime, dormant_days: int) -> dict:
    full = str(item.get("fullName") or item.get("nameWithOwner") or item.get("full_name") or "").strip()
    lic = item.get("license")
    if not isinstance(lic, dict):
        lic = {"key": str(lic)} if lic else {}
    lic_key = str(lic.get("key") or "").strip().lower()
    lic_name = str(lic.get("name") or "").strip()
    pushed = item.get("pushedAt") or ""
    description = item.get("description") or ""
    name = full.split("/", 1)[1]
    flags: list[str] = []
    if bool(item.get("isArchived")):
        flags.append("archived")
    if bool(item.get("isFork")):
        flags.append("fork")
    age_days = days_since(pushed, ref)
    if age_days is None or age_days > dormant_days:
        flags.append("dormant")
    if not lic_key or lic_key in ("other", "noassertion"):
        flags.append("no_clear_license")
    resource_like = detect_resource_like(name, description)
    if resource_like:
        flags.append("resource_like")
    return {
        "fullName": full,
        "url": item.get("url") or f"https://github.com/{full}",
        "description": description,
        "stars": to_int(item.get("stargazersCount")),
        "forks": to_int(item.get("forksCount")),
        "watchers": to_int(item.get("watchersCount")),
        "language": item.get("language") or "",
        "license": {"key": lic_key, "name": lic_name},
        "isArchived": bool(item.get("isArchived")),
        "isFork": bool(item.get("isFork")),
        "hasIssues": item.get("hasIssues"),
        "hasDownloads": item.get("hasDownloads"),
        "openIssues": to_int(item.get("openIssuesCount")),
        "homepage": item.get("homepage") or "",
        "defaultBranch": item.get("defaultBranch") or "",
        "sizeKb": to_int(item.get("size")),
        "pushedAt": pushed,
        "updatedAt": item.get("updatedAt") or "",
        "createdAt": item.get("createdAt") or "",
        "queries": [source],
        "flags": flags,
        "resource_like": resource_like,
    }


def cmd_merge(args: argparse.Namespace) -> int:
    files: list[Path] = []
    if args.dir:
        directory = Path(args.dir)
        if not directory.is_dir():
            die(f"--dir not found: {directory}")
        files.extend(sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() == ".json"))
    for raw_path in args.inputs or []:
        files.append(Path(raw_path))
    unique_files: list[Path] = []
    seen_paths: set[str] = set()
    for path in files:
        key = str(path.resolve()).lower()
        if key not in seen_paths:
            seen_paths.add(key)
            unique_files.append(path)
    if not unique_files:
        die("no input files: pass --dir raw or --inputs file1.json [file2.json ...]")

    ref_date = resolve_as_of(args.as_of)
    ref = as_of_datetime(ref_date)
    seen: dict[str, dict] = {}
    order: list[str] = []
    raw_total = 0
    skipped = 0
    files_used: list[str] = []
    for path in unique_files:
        if not path.is_file():
            die(f"input file not found: {path}")
        try:
            data = read_json(path)
        except Exception as exc:  # noqa: BLE001 - report any parse failure clearly
            die(f"cannot parse JSON {path}: {exc}")
        if isinstance(data, dict) and str(data.get("schema", "")).startswith("github-research/"):
            continue  # helper output sitting in the same folder; ignore it
        if isinstance(data, dict):
            items = data.get("items") or data.get("data") or []
        elif isinstance(data, list):
            items = data
        else:
            items = []
        if not isinstance(items, list):
            die(f"expected a JSON array of repositories in {path}")
        files_used.append(path.name)
        source = path.stem
        for item in items:
            if not isinstance(item, dict):
                skipped += 1
                continue
            raw_total += 1
            full = str(item.get("fullName") or item.get("nameWithOwner") or item.get("full_name") or "").strip()
            if "/" not in full or full.startswith("/") or full.endswith("/"):
                skipped += 1
                continue
            key = full.lower()
            if key in seen:
                if source not in seen[key]["queries"]:
                    seen[key]["queries"].append(source)
                continue
            seen[key] = normalize_search_item(item, source, ref, args.dormant_days)
            order.append(key)

    candidates = [seen[key] for key in order]
    if not candidates:
        die("no repositories found in the input files (did gh search return [] ?)")
    flag_counts = Counter(flag for cand in candidates for flag in cand["flags"])
    payload = {
        "schema": SCHEMA_CANDIDATES,
        "generated_at": now_iso(),
        "as_of": ref_date.isoformat(),
        "dormant_days": args.dormant_days,
        "search_files": files_used,
        "total_raw": raw_total,
        "total_unique": len(candidates),
        "skipped_items": skipped,
        "flag_counts": dict(sorted(flag_counts.items())),
        "candidates": candidates,
    }
    write_json(args.out, payload)
    log(f"merge: {raw_total} raw rows from {len(files_used)} file(s) -> {len(candidates)} unique candidates ({skipped} skipped)")
    log("merge: flags " + (", ".join(f"{k}={v}" for k, v in sorted(flag_counts.items())) or "none"))
    log(f"merge: wrote {args.out}")
    return 0


# --------------------------------------------------------------------------
# enrich (bounded `gh api` calls)
# --------------------------------------------------------------------------

def run_gh_api(endpoint: str, jq: str | None = None, timeout: int = 30) -> tuple[bool, Any, str]:
    cmd = ["gh", "api", endpoint]
    if jq:
        cmd += ["--jq", jq]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout,
        )
    except FileNotFoundError:
        return False, None, "gh executable not found on PATH"
    except subprocess.TimeoutExpired:
        return False, None, f"timeout after {timeout}s"
    except Exception as exc:  # noqa: BLE001
        return False, None, str(exc)
    if proc.returncode != 0:
        lines = [ln for ln in (proc.stderr or proc.stdout or "").splitlines() if ln.strip()]
        err = lines[0] if lines else f"gh exit {proc.returncode}"
        return False, None, err.strip()[:300]
    text = (proc.stdout or "").strip()
    if not text:
        return True, None, ""
    try:
        return True, json.loads(text), ""
    except json.JSONDecodeError:
        return True, text, ""


def compute_signals(result: dict) -> dict:
    root = result.get("root_entries") or []
    root_lower = {str(e["name"]).lower(): e for e in root if isinstance(e, dict) and e.get("name")}
    github_lower = {str(n).lower() for n in (result.get("github_dir_entries") or [])}
    files = (result.get("community") or {}).get("files") or {}

    test_evidence = ""
    for name, entry in root_lower.items():
        if name in TEST_NAMES:
            test_evidence = f"{entry.get('name')} ({entry.get('type') or 'entry'})"
            break
        if name in TEST_CONFIGS:
            test_evidence = str(entry.get("name"))
            break
        if (entry.get("type") == "file") and name.endswith(TEST_SUFFIXES):
            test_evidence = str(entry.get("name"))
            break

    ci_evidence = ""
    if "workflows" in github_lower:
        ci_evidence = ".github/workflows"
    else:
        for name in root_lower:
            if name in CI_ROOT:
                ci_evidence = str(root_lower[name].get("name"))
                break

    has_security = (
        any(n in root_lower for n in ("security.md", "security.txt"))
        or "security.md" in github_lower
        or bool(files.get("security_policy"))
    )
    has_docs_dir = any(
        (e.get("type") == "dir") and str(e.get("name", "")).lower() in DOC_DIRS
        for e in root if isinstance(e, dict)
    )
    has_license_file = (
        any(n.startswith(("license", "licence", "copying")) for n in root_lower)
        or bool(files.get("license"))
    )
    has_contributing = (
        any(n.startswith("contributing") for n in root_lower) or bool(files.get("contributing"))
    )
    has_coc = (
        any(n.startswith(("code_of_conduct", "code-of-conduct")) for n in root_lower)
        or bool(files.get("code_of_conduct")) or bool(files.get("code_of_conduct_file"))
    )
    has_issue_templates = "issue_template" in github_lower or bool(files.get("issue_template"))
    return {
        "has_tests": bool(test_evidence),
        "test_evidence": test_evidence,
        "has_ci": bool(ci_evidence),
        "ci_evidence": ci_evidence,
        "has_security": has_security,
        "has_docs_dir": has_docs_dir,
        "has_license_file": has_license_file,
        "has_contributing": has_contributing,
        "has_code_of_conduct": has_coc,
        "has_issue_templates": has_issue_templates,
    }


def empty_enrichment(full: str) -> dict:
    return {
        "fullName": full,
        "fetched_at": now_iso(),
        "ok": False,
        "api_calls": 0,
        "errors": [],
        "meta": None,
        "readme": {"present": False, "size": 0, "path": ""},
        "root_entries": [],
        "github_dir_entries": [],
        "releases": [],
        "releases_fetched": 0,
        "contributors": None,
        "contributors_capped": False,
        "open_prs": None,
        "open_prs_capped": False,
        "participation": {"available": False, "weeks": 0, "commits_90d": 0, "active_weeks": 0},
        "community": {"health_percentage": None, "files": {}},
        "signals": compute_signals({}),
    }


def enrich_repo(full: str, timeout: int) -> dict:
    result = empty_enrichment(full)

    def call(endpoint: str, jq: str | None = None) -> tuple[bool, Any, str]:
        result["api_calls"] += 1
        return run_gh_api(endpoint, jq, timeout)

    # 1. core metadata
    ok, data, err = call(f"repos/{full}")
    if not ok or not isinstance(data, dict):
        result["errors"].append(f"meta: {err or 'unexpected response'}")
        return result
    lic_obj = data.get("license") if isinstance(data.get("license"), dict) else {}
    result["meta"] = {
        "stars": to_int(data.get("stargazers_count")),
        "forks": to_int(data.get("forks_count")),
        "subscribers": to_int(data.get("subscribers_count")),
        "open_issues_total": to_int(data.get("open_issues_count")),
        "pushed_at": data.get("pushed_at") or "",
        "updated_at": data.get("updated_at") or "",
        "created_at": data.get("created_at") or "",
        "archived": bool(data.get("archived")),
        "fork": bool(data.get("fork")),
        "disabled": bool(data.get("disabled")),
        "license": str(lic_obj.get("spdx_id") or ""),
        "license_name": str(lic_obj.get("name") or ""),
        "default_branch": data.get("default_branch") or "",
        "topics": data.get("topics") or [],
        "has_discussions": bool(data.get("has_discussions")),
        "homepage": data.get("homepage") or "",
        "size_kb": to_int(data.get("size")),
    }

    # 2. README (404 is normal: repo has no README)
    ok, data, err = call(f"repos/{full}/readme")
    if ok and isinstance(data, dict):
        result["readme"] = {
            "present": True,
            "size": to_int(data.get("size")),
            "path": str(data.get("path") or ""),
        }
    elif not ok and "404" not in err and "not found" not in err.lower():
        result["errors"].append(f"readme: {err}")
    elif ok:
        result["errors"].append("readme: unexpected response")

    # 3. root listing
    root_names: list[str] = []
    ok, data, err = call(f"repos/{full}/contents/")
    if ok and isinstance(data, list):
        entries = []
        for entry in data:
            if isinstance(entry, dict) and entry.get("name"):
                entries.append({
                    "name": str(entry["name"]),
                    "type": str(entry.get("type") or ""),
                    "size": to_int(entry.get("size")),
                })
        result["root_entries"] = entries
        root_names = [e["name"] for e in entries]
    else:
        result["errors"].append(f"contents: {err or 'unexpected response'}")

    # 4. .github listing (only if the folder exists)
    if any(n.lower() == ".github" for n in root_names):
        ok, data, err = call(f"repos/{full}/contents/.github")
        if ok and isinstance(data, list):
            result["github_dir_entries"] = [
                str(e.get("name")) for e in data if isinstance(e, dict) and e.get("name")
            ]
        elif not ok and "404" not in err:
            result["errors"].append(f".github: {err}")

    # 5. releases (latest 10, drafts skipped)
    ok, data, err = call(f"repos/{full}/releases?per_page=10")
    if ok and isinstance(data, list):
        releases = []
        for rel in data:
            if not isinstance(rel, dict) or rel.get("draft"):
                continue
            releases.append({
                "tag": str(rel.get("tag_name") or ""),
                "published_at": rel.get("published_at") or "",
                "prerelease": bool(rel.get("prerelease")),
            })
        result["releases"] = releases
        result["releases_fetched"] = len(releases)
    else:
        result["errors"].append(f"releases: {err or 'unexpected response'}")

    # 6. contributor count (capped at 100 by per_page)
    ok, data, err = call(f"repos/{full}/contributors?per_page=100&anon=1", jq="length")
    if ok:
        try:
            count = 0 if data is None else int(data)
            result["contributors"] = count
            result["contributors_capped"] = count >= 100
        except (TypeError, ValueError):
            result["errors"].append("contributors: could not parse length")
    else:
        result["errors"].append(f"contributors: {err}")

    # 7. open PR count (capped at 100)
    ok, data, err = call(f"repos/{full}/pulls?state=open&per_page=100", jq="length")
    if ok:
        try:
            count = 0 if data is None else int(data)
            result["open_prs"] = count
            result["open_prs_capped"] = count >= 100
        except (TypeError, ValueError):
            result["errors"].append("open_prs: could not parse length")
    else:
        result["errors"].append(f"open_prs: {err}")

    # 8. weekly commit participation (last 52 weeks)
    ok, data, err = call(f"repos/{full}/stats/participation")
    if ok and isinstance(data, dict) and isinstance(data.get("all"), list) and data["all"]:
        weeks = [to_int(x) for x in data["all"]]
        result["participation"] = {
            "available": True,
            "weeks": len(weeks),
            "commits_90d": sum(weeks[-13:]),
            "active_weeks": sum(1 for x in weeks if x > 0),
        }
    elif not ok:
        result["errors"].append(f"participation: {err}")
    # empty/202 body: stats not ready yet; stays unavailable without an error entry

    # 9. community profile
    ok, data, err = call(f"repos/{full}/community/profile")
    if ok and isinstance(data, dict):
        files_raw = data.get("files") if isinstance(data.get("files"), dict) else {}
        health = data.get("health_percentage")
        result["community"] = {
            "health_percentage": health if isinstance(health, int) and not isinstance(health, bool) else None,
            "files": {str(k): bool(v) for k, v in files_raw.items()},
        }
    else:
        result["errors"].append(f"community: {err or 'unexpected response'}")

    result["signals"] = compute_signals(result)
    result["ok"] = True
    return result


def recency_points(pushed_at: Any, ref: datetime, max_points: float = 12.0) -> float:
    age = days_since(pushed_at, ref)
    if age is None:
        return 0.0
    if age <= 30:
        return max_points
    if age >= 365:
        return 0.0
    return max_points * (365 - age) / (365 - 30)


def prescreen_score(cand: dict, ref: datetime) -> float:
    stars = max(0, to_int(cand.get("stars")))
    star_pts = 14.0 * min(1.0, math.log10(1 + stars) / 5.0)
    return star_pts + recency_points(cand.get("pushedAt"), ref)


def cmd_enrich(args: argparse.Namespace) -> int:
    if not shutil.which("gh"):
        die("gh CLI not found on PATH; install GitHub CLI and run `gh auth login` first")
    try:
        cand_data = read_json(args.candidates)
    except Exception as exc:  # noqa: BLE001
        die(f"cannot read candidates file {args.candidates}: {exc}")
    candidates = cand_data.get("candidates") or []
    if not candidates:
        die("candidates file has no candidates")
    by_key = {str(c["fullName"]).lower(): c for c in candidates}
    ref_day = resolve_as_of(args.as_of or cand_data.get("as_of"))
    ref = as_of_datetime(ref_day)
    dormant_days = to_int(cand_data.get("dormant_days"), DEFAULT_DORMANT_DAYS)

    selection_note = ""
    if args.repo:
        targets = []
        for name in args.repo:
            cand = by_key.get(name.lower())
            if not cand:
                die(f"--repo {name} is not in candidates.json; add it to a search query first")
            targets.append(cand)
        selection_note = "explicit --repo list"
    else:
        eligible = []
        for cand in candidates:
            flags = set(cand.get("flags") or [])
            if flags & {"archived", "fork", "dormant"}:
                continue
            if cand.get("resource_like") and not args.include_resource_like:
                continue
            eligible.append(cand)
        eligible.sort(
            key=lambda c: (prescreen_score(c, ref), to_int(c.get("stars")), c.get("pushedAt") or ""),
            reverse=True,
        )
        targets = eligible[: max(0, args.top)]
        selection_note = (
            f"top {len(targets)} of {len(eligible)} eligible candidates by prescreen "
            "(log-scaled stars + push recency); archived, fork, dormant and resource-like candidates skipped"
        )
    if not targets:
        die("no targets selected for enrichment (check filters or pass --repo owner/name)")

    # de-duplicate targets while keeping order
    unique_targets: list[dict] = []
    seen: set[str] = set()
    for cand in targets:
        key = str(cand["fullName"]).lower()
        if key not in seen:
            seen.add(key)
            unique_targets.append(cand)
    targets = unique_targets

    repos: dict[str, dict] = {}
    total_calls = 0
    ok_count = 0
    for index, cand in enumerate(targets, start=1):
        full = str(cand["fullName"])
        try:
            entry = enrich_repo(full, args.timeout)
        except Exception as exc:  # noqa: BLE001 - one bad repo must not kill the run
            entry = empty_enrichment(full)
            entry["errors"].append(f"unexpected: {exc}")
        repos[full] = entry
        total_calls += to_int(entry.get("api_calls"))
        if entry.get("ok"):
            ok_count += 1
        status = "ok" if entry.get("ok") else "FAILED"
        err_note = f", {len(entry['errors'])} warning(s)" if entry.get("errors") else ""
        log(f"enrich: [{index}/{len(targets)}] {full} {status} ({entry.get('api_calls', 0)} calls{err_note})")

    payload = {
        "schema": SCHEMA_ENRICHMENT,
        "generated_at": now_iso(),
        "as_of": ref_day.isoformat(),
        "targets": [str(c["fullName"]) for c in targets],
        "selection": selection_note,
        "api_calls_total": total_calls,
        "ok_count": ok_count,
        "failed_count": len(targets) - ok_count,
        "repos": repos,
    }
    write_json(args.out, payload)
    log(f"enrich: {ok_count}/{len(targets)} repos enriched with {total_calls} gh api call(s); wrote {args.out}")
    return 0


# --------------------------------------------------------------------------
# score
# --------------------------------------------------------------------------

def score_repo(cand: dict, enr: dict, ref: datetime) -> dict:
    meta = enr.get("meta") or {}
    signals = enr.get("signals") or {}
    parts: dict[str, dict] = {key: {} for key in DIM_KEYS}
    dim_notes: dict[str, list[str]] = {key: [] for key in DIM_KEYS}
    missing: list[str] = []
    dims: dict[str, float] = {}

    stars = to_int(meta.get("stars"), to_int(cand.get("stars")))
    forks = to_int(meta.get("forks"), to_int(cand.get("forks")))

    # 1. Adoption (20): stars 14, forks 6, log-scaled
    star_pts = 14.0 * min(1.0, math.log10(1 + max(0, stars)) / 5.0)
    fork_pts = 6.0 * min(1.0, math.log10(1 + max(0, forks)) / math.log10(20001))
    parts["adoption"] = {"stars": round(star_pts, 2), "forks": round(fork_pts, 2)}
    dims["adoption"] = star_pts + fork_pts

    # 2. Activity & momentum (20): push recency 12, recent volume 8
    pushed = meta.get("pushed_at") or cand.get("pushedAt")
    push_age = days_since(pushed, ref)
    recency_pts = recency_points(pushed, ref, 12.0)
    if push_age is None:
        dim_notes["activity"].append("Last push date unavailable.")
        missing.append("pushed_at")
    participation = enr.get("participation") or {}
    releases = [r for r in (enr.get("releases") or []) if isinstance(r, dict) and r.get("published_at")]
    rel_90 = sum(1 for r in releases if (days_since(r["published_at"], ref) is not None and days_since(r["published_at"], ref) <= 90))
    if participation.get("available"):
        c90 = to_int(participation.get("commits_90d"))
        if c90 >= 50:
            vol_pts = 8.0
        elif c90 >= 20:
            vol_pts = 6.0
        elif c90 >= 5:
            vol_pts = 4.0
        elif c90 >= 1:
            vol_pts = 2.0
        else:
            vol_pts = 0.0
        vol_source = "commits_90d"
        parts["activity"] = {
            "push_recency": round(recency_pts, 2),
            "recent_volume": vol_pts,
            "days_since_push": push_age,
            "commits_90d": c90,
            "momentum_source": "participation",
        }
    else:
        missing.append("participation")
        if rel_90 >= 2:
            vol_pts = 8.0
        elif rel_90 == 1:
            vol_pts = 5.0
        else:
            vol_pts = 0.0
        vol_source = "releases_fallback"
        dim_notes["activity"].append(
            "Participation stats unavailable; momentum fell back to releases published in the last 90 days."
        )
        parts["activity"] = {
            "push_recency": round(recency_pts, 2),
            "recent_volume": vol_pts,
            "days_since_push": push_age,
            "releases_90d": rel_90,
            "momentum_source": "releases_fallback",
        }
    dims["activity"] = recency_pts + vol_pts

    # 3. Community health (15): contributors 8, open PRs 3, issue hygiene 4
    contributors = enr.get("contributors")
    if contributors is None:
        contrib_pts = 0.0
        missing.append("contributors")
        dim_notes["community"].append("Contributor count unavailable.")
    else:
        contrib_pts = 8.0 * min(1.0, math.log10(1 + max(0, contributors)) / math.log10(201))
    open_prs = enr.get("open_prs")
    if open_prs is None:
        pr_pts = 0.0
        missing.append("open_prs")
        dim_notes["community"].append("Open PR count unavailable.")
    elif open_prs >= 5:
        pr_pts = 3.0
    elif open_prs >= 1:
        pr_pts = 2.0
    else:
        pr_pts = 0.0
    total_open_issues = to_int(meta.get("open_issues_total"), to_int(cand.get("openIssues")))
    if open_prs is None:
        open_issues_only = total_open_issues
    else:
        open_issues_only = max(0, total_open_issues - open_prs)
        if enr.get("open_prs_capped"):
            dim_notes["community"].append("Open PR count hit the 100 cap; open-issue estimate is approximate.")
    if stars > 0:
        per_1k = open_issues_only / stars * 1000.0
    else:
        per_1k = float(open_issues_only)
    if per_1k <= 5:
        hygiene_pts = 4.0
    elif per_1k <= 15:
        hygiene_pts = 3.0
    elif per_1k <= 30:
        hygiene_pts = 2.0
    elif per_1k <= 60:
        hygiene_pts = 1.0
    else:
        hygiene_pts = 0.0
    parts["community"] = {
        "contributors": round(contrib_pts, 2),
        "open_prs": pr_pts,
        "issue_hygiene": hygiene_pts,
        "contributors_count": contributors,
        "contributors_capped": bool(enr.get("contributors_capped")),
        "open_prs_count": open_prs,
        "open_issues_only": open_issues_only,
        "open_issues_per_1k_stars": round(per_1k, 2),
    }
    dims["community"] = contrib_pts + pr_pts + hygiene_pts

    # 4. Maintenance (15): release recency 5, release cadence 5, sustained activity 5
    latest_release_at = ""
    latest_dt: datetime | None = None
    for rel in releases:
        dt = parse_dt(rel.get("published_at"))
        if dt is not None and (latest_dt is None or dt > latest_dt):
            latest_dt = dt
            latest_release_at = str(rel.get("published_at") or "")
    if latest_dt is None:
        rel_recency_pts = 0.0
        dim_notes["maintenance"].append("No published releases found.")
        missing.append("releases")
    else:
        rel_age = max(0, (ref - latest_dt).days)
        if rel_age <= 180:
            rel_recency_pts = 5.0
        elif rel_age <= 365:
            rel_recency_pts = 3.0
        else:
            rel_recency_pts = 1.0
    rel_12mo = sum(1 for r in releases if (days_since(r["published_at"], ref) is not None and days_since(r["published_at"], ref) <= 365))
    if rel_12mo >= 3:
        cadence_pts = 5.0
    elif rel_12mo == 2:
        cadence_pts = 4.0
    elif rel_12mo == 1:
        cadence_pts = 2.0
    else:
        cadence_pts = 0.0
    if participation.get("available"):
        active_weeks = to_int(participation.get("active_weeks"))
        if active_weeks >= 40:
            sustained_pts = 5.0
        elif active_weeks >= 20:
            sustained_pts = 3.5
        elif active_weeks >= 8:
            sustained_pts = 2.0
        elif active_weeks >= 1:
            sustained_pts = 1.0
        else:
            sustained_pts = 0.0
    else:
        active_weeks = None
        sustained_pts = 0.0
        dim_notes["maintenance"].append("Weekly commit participation unavailable; sustained-activity points not awarded.")
    parts["maintenance"] = {
        "release_recency": rel_recency_pts,
        "release_cadence": cadence_pts,
        "sustained_activity": sustained_pts,
        "latest_release_at": latest_release_at,
        "releases_12mo": rel_12mo,
        "releases_12mo_capped": bool(len(releases) >= 10),
        "active_weeks_52": active_weeks,
    }
    dims["maintenance"] = rel_recency_pts + cadence_pts + sustained_pts

    # 5. Documentation & engineering quality (15): README 5, docs 3, tests 4, CI 3
    readme = enr.get("readme") or {}
    readme_bytes = to_int(readme.get("size")) if readme.get("present") else 0
    if readme_bytes >= 8000:
        readme_pts = 5.0
    elif readme_bytes >= 4000:
        readme_pts = 4.0
    elif readme_bytes >= 1500:
        readme_pts = 3.0
    elif readme_bytes >= 400:
        readme_pts = 2.0
    elif readme_bytes >= 1:
        readme_pts = 1.0
    else:
        readme_pts = 0.0
        dim_notes["quality"].append("No README detected.")
    if signals.get("has_docs_dir"):
        docs_pts = 3.0
    elif readme_bytes >= 10000:
        docs_pts = 1.0
        dim_notes["quality"].append("No docs directory; partial credit for README of 10 KB or more.")
    else:
        docs_pts = 0.0
    tests_pts = 4.0 if signals.get("has_tests") else 0.0
    ci_pts = 3.0 if signals.get("has_ci") else 0.0
    parts["quality"] = {
        "readme": readme_pts,
        "docs_dir": docs_pts,
        "tests": tests_pts,
        "ci": ci_pts,
        "readme_bytes": readme_bytes,
        "has_docs_dir": bool(signals.get("has_docs_dir")),
        "test_evidence": signals.get("test_evidence") or "",
        "ci_evidence": signals.get("ci_evidence") or "",
    }
    dims["quality"] = readme_pts + docs_pts + tests_pts + ci_pts

    # 6. Trust & risk (15): license 5, not archived/fork 4, security/community files 3, longevity 3
    spdx = str(meta.get("license") or "").strip()
    spdx_upper = spdx.upper()
    cand_lic_key = str((cand.get("license") or {}).get("key") or "").lower()
    if spdx_upper and spdx_upper not in ("NOASSERTION", "OTHER", "NONE"):
        license_pts = 5.0
    elif spdx_upper in ("NOASSERTION", "OTHER") or (cand_lic_key and cand_lic_key not in ("other", "noassertion")) or signals.get("has_license_file"):
        license_pts = 2.0
        dim_notes["trust"].append("License file/key present but no recognized SPDX identifier.")
    else:
        license_pts = 0.0
        dim_notes["trust"].append("No license detected.")
    if meta.get("archived") or meta.get("disabled"):
        hygiene_status_pts = 0.0
        dim_notes["trust"].append("Repository is archived or disabled.")
    elif meta.get("fork"):
        hygiene_status_pts = 2.0
        dim_notes["trust"].append("Repository is a fork.")
    else:
        hygiene_status_pts = 4.0
    security_pts = 2.0 if signals.get("has_security") else 0.0
    health = (enr.get("community") or {}).get("health_percentage")
    community_pts = 1.0 if isinstance(health, int) and health >= 50 else 0.0
    created = meta.get("created_at") or cand.get("createdAt")
    age_days = days_since(created, ref)
    if age_days is None:
        longevity_pts = 0.0
        missing.append("created_at")
    elif age_days >= 1095:
        longevity_pts = 3.0
    elif age_days >= 365:
        longevity_pts = 2.0
    elif age_days >= 180:
        longevity_pts = 1.0
    else:
        longevity_pts = 0.0
    parts["trust"] = {
        "license": license_pts,
        "hygiene_status": hygiene_status_pts,
        "security_policy": security_pts,
        "community_profile": community_pts,
        "longevity": longevity_pts,
        "license_spdx": spdx,
        "repo_age_days": age_days,
        "has_security": bool(signals.get("has_security")),
        "has_license_file": bool(signals.get("has_license_file")),
        "community_health_percentage": health if isinstance(health, int) else None,
    }
    dims["trust"] = license_pts + hygiene_status_pts + security_pts + community_pts + longevity_pts

    breakdown: dict[str, dict] = {}
    base_score = 0.0
    for key in DIM_KEYS:
        rounded = round(dims[key], 2)
        base_score += rounded
        breakdown[key] = {
            "score": rounded,
            "max": DIM_MAX[key],
            "parts": parts[key],
            "notes": dim_notes[key],
        }
    base_score = round(base_score, 2)
    return {
        "base_score": base_score,
        "breakdown": breakdown,
        "missing_data": missing,
        "latest_release_at": latest_release_at,
    }


def cmd_score(args: argparse.Namespace) -> int:
    try:
        cand_data = read_json(args.candidates)
        enr_data = read_json(args.enrichment)
    except Exception as exc:  # noqa: BLE001
        die(f"cannot read input JSON: {exc}")
    notes: dict = {}
    if args.notes:
        try:
            notes = read_json(args.notes) or {}
        except Exception as exc:  # noqa: BLE001
            die(f"cannot read notes file {args.notes}: {exc}")
    candidates = cand_data.get("candidates") or []
    if not candidates:
        die("candidates file has no candidates")

    enrichment_repos_raw = enr_data.get("repos") or {}
    enrichment_repos = {str(k).lower(): v for k, v in enrichment_repos_raw.items()}
    ref_day = resolve_as_of(args.as_of or enr_data.get("as_of") or cand_data.get("as_of"))
    ref = as_of_datetime(ref_day)
    dormant_days = args.dormant_days if args.dormant_days is not None else to_int(cand_data.get("dormant_days"), DEFAULT_DORMANT_DAYS)
    project_type = args.project_type

    manual_raw = notes.get("manual") if isinstance(notes.get("manual"), dict) else {}
    manual_map = {str(k).lower(): v for k, v in manual_raw.items()}
    manual_keys_used: set[str] = set()
    manual_skipped: list[dict] = []

    excluded: list[dict] = []
    ranked: list[dict] = []
    for cand in candidates:
        full = str(cand.get("fullName") or "")
        key = full.lower()
        enr = enrichment_repos.get(key)
        meta = (enr or {}).get("meta") or {}
        latest_push = meta.get("pushed_at") or cand.get("pushedAt")
        push_age = days_since(latest_push, ref)

        reason = ""
        detail = ""
        flags = set(cand.get("flags") or [])
        if (cand.get("isArchived") or meta.get("archived")) and not args.include_archived:
            reason, detail = "archived", "Repository is archived"
        elif (cand.get("isFork") or meta.get("fork")) and not args.include_forks:
            reason, detail = "fork", "Repository is a fork"
        elif (push_age is None or push_age > dormant_days) and not args.include_dormant:
            reason = "dormant"
            if push_age is None:
                detail = "No push date available"
            else:
                detail = f"No push since {str(latest_push)[:10]} ({push_age} days)"
        elif cand.get("resource_like") and project_type in ("app", "library", "cli") and not args.include_resource_like:
            reason = "resource_like"
            detail = f"Looks like a {cand.get('resource_like')} resource, not a {project_type}"
        elif enr is None:
            reason, detail = "not_enriched", "Outside the enriched top set"
        elif not enr.get("ok") or not meta:
            reason = "enrichment_failed"
            errs = "; ".join(enr.get("errors") or [])[:200]
            detail = errs or "Enrichment failed"
        elif meta.get("disabled"):
            reason, detail = "disabled", "Repository is disabled"

        if reason:
            excluded.append({
                "fullName": full,
                "url": cand.get("url") or f"https://github.com/{full}",
                "reason": reason,
                "detail": detail,
                "stars": to_int(cand.get("stars")),
                "pushed_at": latest_push or "",
            })
            continue

        scored = score_repo(cand, enr, ref)
        base_score = scored["base_score"]

        # manual adjustments (bounded, explainable)
        applied: list[dict] = []
        manual_total = 0.0
        entries = manual_map.get(key)
        if entries:
            manual_keys_used.add(key)
            if isinstance(entries, dict):
                entries = [entries]
            if isinstance(entries, list):
                per_dim: dict[str, float] = {}
                for raw_entry in entries:
                    if not isinstance(raw_entry, dict):
                        manual_skipped.append({"fullName": full, "entry": raw_entry, "reason": "entry is not an object"})
                        continue
                    dim = str(raw_entry.get("dimension") or "").strip().lower()
                    pts_raw = raw_entry.get("points")
                    why = str(raw_entry.get("reason") or "").strip()
                    if dim not in DIM_KEYS:
                        manual_skipped.append({"fullName": full, "entry": raw_entry, "reason": f"unknown dimension '{dim}'"})
                        continue
                    if not isinstance(pts_raw, (int, float)) or isinstance(pts_raw, bool):
                        manual_skipped.append({"fullName": full, "entry": raw_entry, "reason": "points must be a number"})
                        continue
                    if not why:
                        manual_skipped.append({"fullName": full, "entry": raw_entry, "reason": "missing reason"})
                        continue
                    requested = float(pts_raw)
                    current = per_dim.get(dim, 0.0)
                    allowed = max(-5.0, min(5.0, current + requested)) - current
                    if abs(allowed) < 1e-9:
                        manual_skipped.append({"fullName": full, "entry": raw_entry, "reason": "per-dimension cap (+/-5) already reached"})
                        continue
                    per_dim[dim] = current + allowed
                    item = {
                        "dimension": dim,
                        "points": round(allowed, 2),
                        "requested": requested,
                        "reason": why,
                    }
                    if abs(allowed - requested) > 1e-9:
                        item["clamped"] = True
                    applied.append(item)
                manual_total = round(sum(m["points"] for m in applied), 2)

        final_score = round(min(100.0, max(0.0, base_score + manual_total)), 2)
        license_display = meta.get("license") or ""
        if not license_display or license_display.upper() in ("NOASSERTION", "OTHER"):
            license_display = meta.get("license_name") or (cand.get("license") or {}).get("name") or ""
        ranked.append({
            "fullName": full,
            "url": cand.get("url") or f"https://github.com/{full}",
            "homepage": meta.get("homepage") or cand.get("homepage") or "",
            "description": cand.get("description") or "",
            "stars": to_int(meta.get("stars"), to_int(cand.get("stars"))),
            "forks": to_int(meta.get("forks"), to_int(cand.get("forks"))),
            "language": cand.get("language") or "",
            "license": license_display,
            "topics": meta.get("topics") or [],
            "created_at": meta.get("created_at") or cand.get("createdAt") or "",
            "pushed_at": latest_push or "",
            "latest_release_at": scored["latest_release_at"],
            "score": final_score,
            "base_score": base_score,
            "manual_total": manual_total,
            "manual_adjustments": applied,
            "breakdown": scored["breakdown"],
            "missing_data": scored["missing_data"],
            "data_warnings": list(enr.get("errors") or []),
            "queries": cand.get("queries") or [],
        })

    for key, entries in manual_map.items():
        if key not in manual_keys_used:
            manual_skipped.append({
                "fullName": key,
                "entry": entries,
                "reason": "repo is not in the ranked (enriched, passing) list",
            })

    ranked.sort(key=lambda r: (-r["score"], -r["stars"], r["fullName"].lower()))
    for index, item in enumerate(ranked, start=1):
        item["rank"] = index
    # keep "rank" as the first key for readability
    ranked = [{"rank": item.pop("rank"), **item} for item in ranked]
    excluded.sort(key=lambda e: (e["reason"], -e["stars"], e["fullName"].lower()))
    excluded_counts = dict(sorted(Counter(e["reason"] for e in excluded).items()))

    rubric = {
        "total": 100,
        "dimensions": [{"key": k, "label": DIM_LABEL[k], "max": DIM_MAX[k]} for k in DIM_KEYS],
    }
    payload = {
        "schema": SCHEMA_RANKED,
        "generated_at": now_iso(),
        "as_of": ref_day.isoformat(),
        "category": args.category or notes.get("category") or "",
        "rubric": rubric,
        "options": {
            "project_type": project_type,
            "dormant_days": dormant_days,
            "include_archived": bool(args.include_archived),
            "include_forks": bool(args.include_forks),
            "include_dormant": bool(args.include_dormant),
            "include_resource_like": bool(args.include_resource_like),
            "enrichment_targets": len(enr_data.get("targets") or []),
        },
        "counts": {
            "candidates": len(candidates),
            "ranked": len(ranked),
            "excluded": len(excluded),
            "excluded_by_reason": excluded_counts,
            "manual_applied": sum(len(r["manual_adjustments"]) for r in ranked),
        },
        "ranked": ranked,
        "excluded": excluded,
        "manual_skipped": manual_skipped,
    }
    write_json(args.out, payload)
    log(f"score: {len(ranked)} ranked, {len(excluded)} excluded "
        f"({', '.join(f'{k}={v}' for k, v in excluded_counts.items()) or 'none'})")
    for item in ranked[:5]:
        log(f"score:   {item['rank']}. {item['fullName']} {item['score']:.2f} "
            f"(base {item['base_score']:.2f}, manual {signed_pts(item['manual_total'])})")
    if manual_skipped:
        log(f"score: WARNING {len(manual_skipped)} manual adjustment(s) skipped; see manual_skipped in {args.out}")
    log(f"score: wrote {args.out}")
    return 0


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------

def as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [clean_text(v) for v in value if clean_text(v)]
    text = clean_text(value)
    return [text] if text else []


def auto_constraints(ranked: dict) -> str:
    opts = ranked.get("options") or {}
    return (
        f"Project type: {opts.get('project_type', 'any')}; dormant cutoff: no push for "
        f"{opts.get('dormant_days', DEFAULT_DORMANT_DAYS)}+ days; include archived={bool(opts.get('include_archived'))}, "
        f"forks={bool(opts.get('include_forks'))}, dormant={bool(opts.get('include_dormant'))}; "
        f"enrichment set: top {opts.get('enrichment_targets', '?')} candidates. Defaults were used where the user gave no constraint."
    )


def fallback_summary(item: dict) -> str:
    desc = clean_text(item.get("description"))
    if not desc:
        desc = "No description was provided in the repository metadata."
    elif not desc.endswith((".", "!", "?")):
        desc += "."
    lang = item.get("language") or "unknown language"
    lic = item.get("license") or "no detected license"
    last = str(item.get("pushed_at") or "")[:10] or "unknown"
    first = (
        f"{desc} It has {to_int(item.get('stars')):,} stars and {to_int(item.get('forks')):,} forks, "
        f"is written in {lang}, uses {lic}, and was last pushed on {last}."
    )
    signals = []
    if item.get("breakdown", {}).get("quality", {}).get("parts", {}).get("test_evidence"):
        signals.append("tests")
    if item.get("breakdown", {}).get("quality", {}).get("parts", {}).get("ci_evidence"):
        signals.append("CI")
    if item.get("breakdown", {}).get("trust", {}).get("parts", {}).get("has_security"):
        signals.append("a security policy")
    if signals:
        if len(signals) == 1:
            signal_text = signals[0]
        elif len(signals) == 2:
            signal_text = f"{signals[0]} and {signals[1]}"
        else:
            signal_text = ", ".join(signals[:-1]) + ", and " + signals[-1]
        second = f"Automated metadata checks detected {signal_text} in the repository."
    else:
        second = "Automated checks did not detect tests, CI, or a security policy from repository metadata."
    return first + " " + second


def render_report(ranked: dict, notes: dict, category: str | None = None, report_date: str | None = None) -> str:
    items = ranked.get("ranked") or []
    excluded = ranked.get("excluded") or []
    counts = ranked.get("counts") or {}
    options = ranked.get("options") or {}
    rubric = ranked.get("rubric") or {}
    dims = rubric.get("dimensions") or [{"key": k, "label": DIM_LABEL[k], "max": DIM_MAX[k]} for k in DIM_KEYS]
    dim_keys = [d["key"] for d in dims]
    dim_max = {d["key"]: d["max"] for d in dims}
    short = {"adoption": "Ad", "activity": "Act", "community": "Com", "maintenance": "Mnt", "quality": "Qual", "trust": "Tr"}

    cat = clean_text(category or notes.get("category") or ranked.get("category")) or "GitHub repositories"
    date_str = clean_text(report_date or notes.get("date") or ranked.get("as_of")) or date.today().isoformat()
    constraints = clean_text(notes.get("constraints")) or auto_constraints(ranked)
    deep = notes.get("deep_dive") if isinstance(notes.get("deep_dive"), dict) else {}
    summaries = notes.get("summary") if isinstance(notes.get("summary"), dict) else {}
    excluded_counts = counts.get("excluded_by_reason") or {}

    lines: list[str] = []
    add = lines.append
    add(f"# GitHub Research: {cat}")
    add("")
    add(f"- **Date:** {date_str}")
    add(f"- **Ranked repositories:** {len(items)} (from {to_int(counts.get('candidates'))} unique candidates; {len(excluded)} filtered out)")
    add(f"- **Scope and constraints:** {constraints}")
    add("")

    # ---- ranked table
    add("## Ranked repositories")
    add("")
    if items:
        dim_headers = "/".join(short.get(k, k) for k in dim_keys)
        add(f"| # | Repository | Score | Stars | Forks | Language | License | Last push | Score breakdown ({dim_headers}) |")
        add("|---:|---|---:|---:|---:|---|---|---|---|")
        for item in items:
            bd = item.get("breakdown") or {}
            breakdown_txt = " / ".join(fmt_pts(float(bd.get(k, {}).get("score", 0.0))) for k in dim_keys)
            add(
                f"| {item.get('rank')} | [{md_cell(item.get('fullName'))}]({item.get('url')}) | "
                f"{fmt_pts(float(item.get('score', 0.0)))} | {to_int(item.get('stars')):,} | "
                f"{to_int(item.get('forks')):,} | {md_cell(item.get('language')) or 'n/a'} | "
                f"{md_cell(item.get('license')) or 'None'} | {clean_text(str(item.get('pushed_at') or '')[:10]) or 'n/a'} | "
                f"{breakdown_txt} |"
            )
        add("")
        legend = ", ".join(f"{short.get(d['key'], d['key'])} = {d['label']} (max {d['max']})" for d in dims)
        add(f"Breakdown order: {legend}. Scores are out of 100; see Methodology for formulas.")
    else:
        add("No repositories passed the filters. Widen the search, relax filters, or enrich more candidates.")
    add("")

    # ---- summaries
    add("## Repository summaries")
    add("")
    if items:
        for item in items:
            full = item.get("fullName") or ""
            summary = clean_text(summaries.get(full) or summaries.get(str(full).lower()))
            if not summary:
                summary = fallback_summary(item)
            add(f"### {item.get('rank')}. [{full}]({item.get('url')}) - {fmt_pts(float(item.get('score', 0.0)))}/100")
            add("")
            add(summary)
            add("")
    else:
        add("No summaries: the ranked list is empty.")
        add("")

    # ---- deep dives
    add("## Deep dives")
    add("")
    deep_rendered = 0
    for item in items:
        full = item.get("fullName") or ""
        detail = deep.get(full) or deep.get(str(full).lower())
        if not isinstance(detail, dict):
            continue
        deep_rendered += 1
        add(f"### {item.get('rank')}. [{full}]({item.get('url')}) - {fmt_pts(float(item.get('score', 0.0)))}/100")
        add("")
        fit = clean_text(detail.get("fit") or detail.get("who_for") or detail.get("verdict"))
        if fit:
            add(f"**Who it is for:** {fit}")
            add("")
        strengths = as_list(detail.get("strengths"))
        if strengths:
            add("**Strengths:**")
            for entry in strengths:
                add(f"- {entry}")
            add("")
        weaknesses = as_list(detail.get("weaknesses") or detail.get("weaknesses_risks") or detail.get("risks"))
        if weaknesses:
            add("**Weaknesses and risks:**")
            for entry in weaknesses:
                add(f"- {entry}")
            add("")
        alternatives = as_list(detail.get("alternatives"))
        if alternatives:
            add("**Alternatives:** " + "; ".join(alternatives))
            add("")
    ranked_names = {str(i.get("fullName", "")).lower() for i in items}
    for key, detail in deep.items():
        if str(key).lower() in ranked_names or not isinstance(detail, dict):
            continue
        deep_rendered += 1
        add(f"### {key} (not in ranked list)")
        add("")
        fit = clean_text(detail.get("fit") or detail.get("who_for") or detail.get("verdict"))
        if fit:
            add(f"**Who it is for:** {fit}")
            add("")
        for label, field in (("Strengths", "strengths"), ("Weaknesses and risks", "weaknesses"), ("Alternatives", "alternatives")):
            vals = as_list(detail.get(field))
            if vals:
                add(f"**{label}:** " + ("; ".join(vals) if field == "alternatives" else ""))
                if field != "alternatives":
                    for entry in vals:
                        add(f"- {entry}")
                add("")
    if deep_rendered == 0:
        add("No deep-dive notes were supplied for this run. Add them to notes.json under `deep_dive` and re-run the report step.")
        add("")

    # ---- score details
    add("## Score details")
    add("")
    if items:
        header = "| Repository | " + " | ".join(f"{d['label']} ({d['max']})" for d in dims) + " | Manual | Total |"
        align = "|---|" + "|".join("---:" for _ in dims) + "|---:|---:|"
        add(header)
        add(align)
        for item in items:
            bd = item.get("breakdown") or {}
            cells = " | ".join(fmt_pts(float(bd.get(k, {}).get("score", 0.0))) for k in dim_keys)
            add(
                f"| [{md_cell(item.get('fullName'))}]({item.get('url')}) | {cells} | "
                f"{signed_pts(float(item.get('manual_total', 0.0)))} | {fmt_pts(float(item.get('score', 0.0)))} |"
            )
        add("")
    else:
        add("No scored repositories.")
        add("")

    # ---- methodology
    add("## Methodology")
    add("")
    add("1. **Discovery:** category searches ran through `gh search repos` with several query angles; each raw JSON export was saved under `raw/` in the run folder.")
    queries = notes.get("queries") if isinstance(notes.get("queries"), list) else []
    if queries:
        add("")
        add("   Queries used:")
        for query in queries:
            add(f"   - `{clean_text(query)}`")
        add("")
    add(
        f"2. **Merge and filter:** raw rows were de-duplicated into `candidates.json` "
        f"({to_int(counts.get('candidates'))} unique candidates). Excluded before scoring: "
        + (", ".join(f"{k} ({v})" for k, v in excluded_counts.items()) or "none")
        + ". Forks, archived, dormant, and list/course-like candidates are filtered by default; flags were recomputed at scoring time."
    )
    add(
        f"3. **Enrichment:** the top {options.get('enrichment_targets', '?')} prescreened candidates were enriched with `gh api` "
        "(repository metadata, README size, root and `.github` listings, latest 10 releases, contributors, open PRs, 52-week "
        "commit participation, community profile). Request volume was bounded at about 9 core REST calls per repository; "
        "failed calls were recorded as warnings and never aborted the run."
    )
    add(
        f"4. **Scoring:** a transparent 100-point rubric was computed on a {ranked.get('as_of')} snapshot. Manual notes may add "
        "or subtract points per dimension (capped at +/-5 per dimension, total clamped to 0-100), each with a written reason."
    )
    add("")
    add("| Dimension | Max | Signals and scoring |")
    add("|---|---:|---|")
    add("| Adoption | 20 | Stars: 14 x min(1, log10(1 + stars) / 5). Forks: 6 x min(1, log10(1 + forks) / log10(20001)). Log scaling keeps huge star counts from dominating. |")
    add("| Activity & momentum | 20 | Push recency: 12 if pushed within 30 days, falling linearly to 0 at 365 days. Recent volume: 8 for commits in the last 90 days from participation stats (>=50: 8, >=20: 6, >=5: 4, >=1: 2); if stats are unavailable, releases published in the last 90 days are used instead (>=2: 8, 1: 5). |")
    add("| Community health | 15 | Contributors: 8 x min(1, log10(1 + contributors) / log10(201)). Open PRs: 3 if >=5, 2 if 1-4. Issue hygiene: 4 when open issues (excluding PRs) per 1,000 stars is <=5, then 3 at <=15, 2 at <=30, 1 at <=60, else 0. |")
    add("| Maintenance | 15 | Latest release age: 5 if <=180 days, 3 if <=365 days, 1 if older. Release cadence: 5 for >=3 releases in 12 months, 4 for 2, 2 for 1. Sustained activity: 5 if 40+ active weeks in the last 52, 3.5 for 20+, 2 for 8+, 1 for 1+. |")
    add("| Documentation & engineering quality | 15 | README size: 5 if >=8 KB, 4 if >=4 KB, 3 if >=1.5 KB, 2 if >=400 B, 1 if smaller. Docs directory: 3 (a README of 10 KB+ alone: 1). Tests detected in the root tree: 4. CI config detected: 3. |")
    add("| Trust & risk | 15 | Recognized SPDX license: 5 (license file or unclear license: 2). Not archived, disabled, or a fork: 4 (fork: 2). Security policy file: 2. Community health profile >=50%: 1. Longevity: 3 if 3+ years old, 2 if 1+ year, 1 if 180+ days. |")
    add("")
    adjustment_lines: list[str] = []
    for item in items:
        for adj in item.get("manual_adjustments") or []:
            adjustment_lines.append(
                f"- {item.get('fullName')} - {adj.get('dimension')} {signed_pts(float(adj.get('points', 0.0)))}: {clean_text(adj.get('reason'))}"
            )
    add("### Manual adjustments")
    add("")
    if adjustment_lines:
        lines.extend(adjustment_lines)
    else:
        add("None applied.")
    add("")
    skipped = ranked.get("manual_skipped") or []
    if skipped:
        add("Skipped manual notes:")
        for entry in skipped:
            add(f"- {clean_text(entry.get('fullName'))}: {clean_text(entry.get('reason'))}")
        add("")

    # ---- caveats
    add("## Caveats and limits")
    add("")
    for text in [
        "GitHub repository search caps results per query and is not exhaustive. Several query angles reduce blind spots but cannot eliminate them.",
        "Stars can be bought, gamed, or inherited from past popularity. The rubric log-scales stars and blends in forks, contributor depth, releases, and maintenance signals, but popularity is still only a proxy for quality.",
        f"All metrics are a snapshot from {ranked.get('as_of')}; fast-moving projects can change rank within weeks, and API fields (for example participation stats) can be temporarily unavailable.",
        f"Automated enrichment covers only the top {options.get('enrichment_targets', '?')} prescreened candidates. Long-tail projects were not inspected in depth and could be undervalued.",
        "Automated signals describe metadata and repository structure, not code quality: no code review, dependency audit, or security assessment was performed. README size and file presence are proxies.",
        "\"Best\" depends on the criteria. Change the scope (language, license, project type, must-haves, manual notes) and the ranking changes.",
    ]:
        add(f"- {text}")
    for extra in as_list(notes.get("caveats")):
        add(f"- {extra}")
    add("")

    # ---- sources
    add("## Sources")
    add("")
    if items:
        add("Repository links:")
        for item in items:
            add(f"- [{item.get('fullName')}]({item.get('url')})")
        add("")
    extra_sources = notes.get("sources") if isinstance(notes.get("sources"), list) else []
    if extra_sources:
        add("Additional sources:")
        for src in extra_sources:
            if isinstance(src, dict):
                title = clean_text(src.get("title") or src.get("url"))
                url = str(src.get("url") or "").strip()
                add(f"- [{title}]({url})" if url else f"- {title}")
            else:
                text = clean_text(src)
                add(f"- [{text}]({text})" if text.startswith("http") else f"- {text}")
        add("")
    add("- Data: GitHub repository search and REST endpoints through the authenticated `gh` CLI; working files (`candidates.json`, `enrichment.json`, `ranked.json`, `notes.json`) are in the run folder.")
    add("- References: [GitHub repository search syntax](https://docs.github.com/search-github/searching-on-github/searching-for-repositories), [GitHub REST API](https://docs.github.com/rest)")
    add("")

    # ---- excluded
    add("## Filtered candidates")
    add("")
    if excluded:
        add("| Repository | Stars | Reason | Detail |")
        add("|---|---:|---|---|")
        for entry in excluded:
            add(
                f"| [{md_cell(entry.get('fullName'))}]({entry.get('url')}) | {to_int(entry.get('stars')):,} | "
                f"{md_cell(entry.get('reason'))} | {md_cell(entry.get('detail'))} |"
            )
        add("")
    else:
        add("No candidates were filtered out.")
        add("")
    add(f"_Generated by github-research helper on {clean_text(ranked.get('generated_at'))}._")
    add("")
    return "\n".join(lines)


def cmd_report(args: argparse.Namespace) -> int:
    try:
        ranked = read_json(args.ranked)
    except Exception as exc:  # noqa: BLE001
        die(f"cannot read ranked file {args.ranked}: {exc}")
    notes: dict = {}
    if args.notes:
        try:
            notes = read_json(args.notes) or {}
        except Exception as exc:  # noqa: BLE001
            die(f"cannot read notes file {args.notes}: {exc}")
    text = render_report(ranked, notes, category=args.category, report_date=args.date)
    write_text(args.out, text)
    log(f"report: wrote {args.out} ({len(text.splitlines())} lines)")
    return 0


# --------------------------------------------------------------------------
# template
# --------------------------------------------------------------------------

def cmd_template(args: argparse.Namespace) -> int:
    try:
        ranked = read_json(args.ranked)
    except Exception as exc:  # noqa: BLE001
        die(f"cannot read ranked file {args.ranked}: {exc}")
    target = Path(args.out)
    if target.exists() and not args.force:
        die(f"{target} already exists; pass --force to overwrite")
    notes = {
        "category": ranked.get("category") or "",
        "date": ranked.get("as_of") or date.today().isoformat(),
        "constraints": "",
        "queries": [],
        "summary": {},
        "deep_dive": {},
        "manual": {},
        "caveats": [],
        "sources": [],
    }
    for index, item in enumerate(ranked.get("ranked") or []):
        full = str(item.get("fullName") or "")
        notes["summary"][full] = ""
        if index < max(0, args.deep):
            notes["deep_dive"][full] = {"fit": "", "strengths": [], "weaknesses": [], "alternatives": []}
    write_json(target, notes)
    log(f"template: wrote {target} ({len(notes['summary'])} summaries, {len(notes['deep_dive'])} deep dives)")
    return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gh_repo_research.py",
        description="Deterministic helper for the github-research skill: merge, enrich, score, report, template.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("merge", help="merge raw gh search JSON exports into candidates.json")
    p.add_argument("--dir", help="folder of raw search JSON files (all *.json, sorted)")
    p.add_argument("--inputs", nargs="+", help="explicit raw JSON files")
    p.add_argument("--out", required=True, help="output candidates.json path")
    p.add_argument("--as-of", help="reference date YYYY-MM-DD (default: today UTC)")
    p.add_argument("--dormant-days", type=int, default=DEFAULT_DORMANT_DAYS,
                   help=f"days without a push before a repo is flagged dormant (default {DEFAULT_DORMANT_DAYS})")
    p.set_defaults(func=cmd_merge)

    p = sub.add_parser("enrich", help="fetch bounded repo metadata with gh api for top candidates")
    p.add_argument("--candidates", required=True, help="candidates.json from merge")
    p.add_argument("--out", required=True, help="output enrichment.json path")
    p.add_argument("--top", type=int, default=12, help="number of prescreened candidates to enrich (default 12)")
    p.add_argument("--repo", action="append", help="explicit owner/name to enrich (repeatable); overrides --top")
    p.add_argument("--include-resource-like", action="store_true", help="allow resource-like candidates in automatic selection")
    p.add_argument("--as-of", help="reference date YYYY-MM-DD for prescreen recency (default: candidates as_of)")
    p.add_argument("--timeout", type=int, default=30, help="per-request timeout in seconds (default 30)")
    p.set_defaults(func=cmd_enrich)

    p = sub.add_parser("score", help="apply the 100-point rubric (+ optional manual notes) and write ranked.json")
    p.add_argument("--candidates", required=True, help="candidates.json from merge")
    p.add_argument("--enrichment", required=True, help="enrichment.json from enrich")
    p.add_argument("--notes", help="optional notes.json (manual adjustments are read from its 'manual' key)")
    p.add_argument("--out", required=True, help="output ranked.json path")
    p.add_argument("--category", help="category label stored in ranked.json")
    p.add_argument("--project-type", choices=["app", "library", "cli", "list", "any"], default="app",
                   help="app/library/cli exclude resource-like repos such as awesome lists; list/any keep them (default app)")
    p.add_argument("--include-archived", action="store_true")
    p.add_argument("--include-forks", action="store_true")
    p.add_argument("--include-dormant", action="store_true")
    p.add_argument("--include-resource-like", action="store_true")
    p.add_argument("--dormant-days", type=int, help="override days without a push before a repo counts as dormant")
    p.add_argument("--as-of", help="reference date YYYY-MM-DD (default: enrichment/candidates as_of)")
    p.set_defaults(func=cmd_score)

    p = sub.add_parser("report", help="render report.md from ranked.json and optional notes.json")
    p.add_argument("--ranked", required=True, help="ranked.json from score")
    p.add_argument("--notes", help="optional notes.json (summaries, deep dives, constraints, caveats, sources)")
    p.add_argument("--out", required=True, help="output report.md path")
    p.add_argument("--category", help="override category label in the report title")
    p.add_argument("--date", help="override report date (YYYY-MM-DD)")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("template", help="write a starter notes.json for a ranked.json")
    p.add_argument("--ranked", required=True, help="ranked.json from score")
    p.add_argument("--out", required=True, help="output notes.json path")
    p.add_argument("--deep", type=int, default=8, help="number of top repos that get a deep_dive entry (default 8)")
    p.add_argument("--force", action="store_true", help="overwrite an existing notes file")
    p.set_defaults(func=cmd_template)

    return parser


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
