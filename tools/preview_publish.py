#!/usr/bin/env python3
"""Build the preview of this branch (next) as its own small site, and put it on a separate GitHub Pages
address that you name. The preview is unlisted and can't send alerts:
  - the app's files from this copy's web/, named as design/brand.json's preview target (the working name);
  - the data from a site that's already built (the published site's data/: --data, default site/);
  - no goal alerts (no alerts/ folder, no health file), no Web Push sign-up, no error reports;
  - asks search engines to stay away (robots.txt and a robots tag on the page).

  python3 tools/preview_publish.py --build-only [--out DIR] [--data SITE]
        build it into DIR (default: a folder in the system's temp space) and stop; nothing leaves this computer
  python3 tools/preview_publish.py --push https://github.com/OWNER/PREVIEW-REPO.git [--domain HOST] --yes
        build it, then replace everything on that repository's branch with it (one new commit)

Without --yes (or --build-only) it only prints what it would do, and does nothing. It refuses to build
into the published site's folder or to push to the published site's repository, and refuses a preview
that would share the published site's web address (origin): pages from one origin share their saved
settings, offline copies and service workers, so the preview would mix with the real app on a phone that
has both. The preview goes in a repository of another GitHub account or organization (its own
OWNER.github.io), or on a domain of its own (--domain, written to CNAME).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import paths  # noqa: E402

DEFAULT_OUT = os.path.join(tempfile.gettempdir(), "rdl-preview")
ROBOTS_TXT = "User-agent: *\nDisallow: /\n"
ROBOTS_META = '<meta name="robots" content="noindex, nofollow">'
PREVIEW_OFF = ("push", "errors")          # season.json settings the preview leaves out (alert sign-up, error reports)


def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True)


def repo_id(url):
    """"owner/name" (lowercase) of a GitHub address, or the path itself for anything else."""
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", (url or "").strip())
    return m.group(1).lower() if m else os.path.realpath(url) if url and os.path.exists(url) else (url or "").strip().lower()


def production_repos():
    """The published site's repository (this copy's origin, and site/'s if it has one)."""
    out = set()
    for d in (HERE, os.path.join(HERE, "site")):
        u = git(d, "remote", "get-url", "origin").stdout.strip() if os.path.isdir(d) else ""
        if u:
            out.add(repo_id(u))
    return out


def out_problem(out):
    """Why the preview mustn't be built into `out`, or None."""
    real = os.path.realpath(out)
    if real == os.path.realpath(os.path.join(HERE, "site")) or real == os.path.realpath(HERE):
        return f"{out} is the published site's folder (or the project); the preview goes somewhere of its own"
    if os.path.exists(os.path.join(out, ".git")):
        u = git(out, "remote", "get-url", "origin").stdout.strip()
        if u and repo_id(u) in production_repos():
            return f"{out} is a copy of the published site's repository"
    import export_site
    return export_site.site_folder_problem(out, built=False)


def production_origins():
    """The published site's web address(es), scheme and host only: its own domain (site/CNAME) if it has
    one, else its GitHub Pages host, OWNER.github.io."""
    out = set()
    try:
        with open(os.path.join(HERE, "site", "CNAME")) as f:
            host = f.read().strip().lower()
        if host:
            out.add(f"https://{host}")
    except OSError:
        pass
    if not out:
        out = {f"https://{r.split('/')[0]}.github.io" for r in production_repos() if re.fullmatch(r"[^/\s]+/[^/\s]+", r)}
    return out


def preview_origin(url, domain=None):
    """Where the preview would be served (scheme and host), or None for a repository that isn't on GitHub."""
    if domain:
        return f"https://{domain.strip().lower()}"
    m = re.search(r"github\.com[:/]([^/]+)/", (url or "").strip())
    return f"https://{m.group(1).lower()}.github.io" if m else None


def push_problem(url, branch, domain=None):
    if not url:
        return "no repository to push to (--push)"
    if repo_id(url) in production_repos():
        return f"{url} is the published site's repository: the preview never goes there"
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", branch or "") or branch in ("main", "next"):
        return f"branch {branch!r} isn't a branch the preview may replace"
    if domain is not None and not re.fullmatch(r"(?=.{4,253}$)([a-z0-9-]{1,63}\.)+[a-z]{2,63}", domain.strip().lower()):
        return f"{domain!r} isn't a web domain (like preview.example.org)"
    origin = preview_origin(url, domain)
    if origin and origin in production_origins():
        return (f"the preview would be served from {origin}, the same web address as the published site, so a phone "
                "with both would mix their saved settings, offline copies and service workers. Put it in a repository "
                "of another GitHub account or organization, or give it its own domain (--domain); ops/preview.md")
    return None


def head():
    return git(HERE, "rev-parse", "--short", "HEAD").stdout.strip() or "unknown"


def data_files(site):
    """The data a built site's phones load (data/*.json and below, site_role "app")."""
    import export_site
    return [rel for rel in export_site.site_files(site) if rel.startswith("data/") and export_site.site_role(rel) == "app"]


def plan(a, b=None):
    import brand
    name = (b or {}).get("name") or brand.load(brand.preview_target())["name"]
    lines = [f"Preview of {git(HERE, 'branch', '--show-current').stdout.strip() or 'this copy'} at {head()}, named "
             f"\"{name}\" (design/brand.json targets.{brand.preview_target()})",
             f"  build into: {a.out}",
             f"  app from:   {os.path.join(HERE, 'web')}",
             f"  data from:  {paths.site_data(a.data, league='d3-womens-hockey')}",
             "  left out:   goal alerts (alerts/, the health file), Web Push sign-up, error reports",
             "  added:      robots.txt and a robots tag, so search engines stay away"]
    if a.push:
        lines.append(f"  then push:  replace everything on {a.push} branch {a.branch} with the build (one commit)")
        where = preview_origin(a.push, a.domain)
        if where:
            lines.append(f"  served at:  {where}")
    return "\n".join(lines)


def build(out, data_site, domain=None):
    """Build the preview into `out` (with a CNAME for `domain`, if given). Returns the brand it was named with."""
    import export_site
    problem = out_problem(out)
    if problem:
        raise SystemExit(f"preview: {problem}; not building")
    if not os.path.isfile(paths.site_data(data_site, "season.json", league="d3-womens-hockey")):
        raise SystemExit(f"preview: no data/season.json in {data_site} (--data: a built site, such as site/ after an "
                         "update, or a copy of the published branch)")
    if os.path.isdir(out):                       # an earlier preview: start clean (its .git stays)
        for name in os.listdir(out):
            if name != ".git":
                p = os.path.join(out, name)
                shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
    os.makedirs(out, exist_ok=True)
    for rel in data_files(data_site):
        dst = os.path.join(out, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(data_site, rel), dst)
    p = paths.site_data(out, "season.json", league="d3-womens-hockey")
    with open(p) as f:
        season = json.load(f)
    for k in PREVIEW_OFF:
        season.pop(k, None)
    with open(p, "w") as f:
        json.dump(season, f, separators=(",", ":"), sort_keys=True)
    b = export_site.publish_web(out, root=HERE, checked=True)        # publish=False: the preview target
    shutil.rmtree(os.path.join(out, "alerts"), ignore_errors=True)
    for rel in export_site.JOB_DATA:
        if os.path.exists(os.path.join(out, rel)):
            os.remove(os.path.join(out, rel))
    page = os.path.join(out, "index.html")
    with open(page) as f:
        text = f.read()
    if ROBOTS_META not in text:
        text = text.replace("<head>", "<head>\n" + ROBOTS_META, 1)
    with open(page, "w") as f:
        f.write(text)
    export_site.prune_site(out)
    export_site.stamp(out, b)
    with open(os.path.join(out, "robots.txt"), "w") as f:
        f.write(ROBOTS_TXT)
    open(os.path.join(out, ".nojekyll"), "w").close()
    if domain:
        with open(os.path.join(out, "CNAME"), "w") as f:
            f.write(domain.strip().lower() + "\n")
    return b


def push(out, url, branch):
    """Replace everything on url's branch with the build in `out`: one commit on top (history kept)."""
    work = tempfile.mkdtemp(prefix="rdl-preview-push-")
    try:
        r = subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", branch, url, work], capture_output=True, text=True)
        if r.returncode != 0:
            # only a branch the repository doesn't have yet (or a new, empty repository) starts afresh: a clone
            # that failed for any other reason (the repository unreachable, a busy computer) must not become a
            # new history that the push then can't put over the branch's own
            ls = subprocess.run(["git", "ls-remote", "--exit-code", "--heads", url, branch], capture_output=True, text=True)
            if ls.returncode != 2:                 # 0: the branch is there; anything else: couldn't ask
                raise SystemExit(f"preview: couldn't fetch {url} branch {branch} ({(r.stderr or ls.stderr).strip()[:300]})")
            shutil.rmtree(work, ignore_errors=True)
            os.makedirs(work)
            for a in (("init", "-q"), ("checkout", "-q", "--orphan", branch), ("remote", "add", "origin", url)):
                if git(work, *a).returncode != 0:
                    raise SystemExit(f"preview: couldn't set up {url}")
        for name in os.listdir(work):
            if name != ".git":
                p = os.path.join(work, name)
                shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
        shutil.copytree(out, work, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git"))
        git(work, "add", "-A")
        if not git(work, "status", "--porcelain").stdout.strip():
            print("preview: already up to date; nothing pushed")
            return True
        c = git(work, "commit", "-q", "-m", f"Preview of next at {head()}")
        if c.returncode != 0:
            raise SystemExit(f"preview: couldn't commit ({c.stderr.strip()[:200]})")
        r = git(work, "push", "-q", "origin", f"HEAD:{branch}")
        if r.returncode != 0:
            raise SystemExit(f"preview: push failed ({r.stderr.strip()[:300]})")
        print(f"preview: pushed to {url} branch {branch}")
        return True
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the unlisted preview of this branch; push it only with --yes.")
    ap.add_argument("--out", default=DEFAULT_OUT, help="where to build (missing, empty or an earlier preview)")
    ap.add_argument("--data", default=os.path.join(HERE, "site"), help="a built site to take the data from")
    ap.add_argument("--push", metavar="REPO", help="the preview's own repository (never the published site's)")
    ap.add_argument("--branch", default="gh-pages")
    ap.add_argument("--domain", help="the preview's own web domain (written to CNAME), if it isn't served as OWNER.github.io")
    ap.add_argument("--build-only", action="store_true", help="build and stop: nothing leaves this computer")
    ap.add_argument("--yes", action="store_true", help="really do it (without it, only says what it would do)")
    a = ap.parse_args(argv)
    if a.push and a.build_only:
        ap.error("--push and --build-only don't go together")
    problem = out_problem(a.out) or (push_problem(a.push, a.branch, a.domain) if a.push else None)
    print(plan(a))
    if problem:
        print(f"refused: {problem}")
        return 2
    if not a.yes and not a.build_only:
        print("Nothing done: add --yes to do this" + ("" if a.push else " (or --build-only to just build)") + ".")
        return 2
    b = build(a.out, a.data, a.domain)
    with open(os.path.join(a.out, "version.json")) as f:
        print(f"built: {a.out} ({b['name']}, version {json.load(f)['v']})")
    if a.push:
        push(a.out, a.push, a.branch)
    return 0


if __name__ == "__main__":
    sys.exit(main())
