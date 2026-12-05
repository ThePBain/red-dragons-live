# The preview site for next

A second, unlisted copy of the app on its own web address, for trying next before it replaces the
published site. It runs next's app on next's own build of today's data, under the working name
(design/brand.json `targets.preview`), and it is built so it can't affect anyone using the real app:

- no goal alerts: no alert job files, no Web Push sign-up, no ntfy channel;
- no error reports (they'd mix with the real app's);
- search engines are asked to stay away (robots.txt and a robots tag); the working name isn't cleared
  for public use, so don't share the address widely;
- it never pushes to the published site's repository (`tools/preview_publish.py` refuses);
- it never shares the published site's web address. A browser keeps saved settings (followed teams and
  other saved data), the offline copy and the service worker per web address (scheme and host),
  not per folder, so a preview at `thepbain.github.io/anything` would share all of those with the real
  app at `thepbain.github.io/red-dragons-live` on a phone that has both: next's newer saved data would
  meet the real app's, and either app's update could delete the other's offline copy.
  `tools/preview_publish.py` refuses that address. The preview lives in a repository of another
  GitHub account or organization (its own `NAME.github.io`), or on a domain of its own.

One thing it does share: scorer mode and accounts talk to the same Supabase project as the real app.
Entries typed into the preview's scorer mode are real entries.

## How it's built

- `python3 tools/preview_publish.py --build-only` builds it into a temp folder on the Mac (data from
  `site/`). Nothing leaves the computer.
- On GitHub, every push to `next` runs `.github/workflows/preview.yml` on a macOS machine (the Mac's
  Python 3.9 and Google Chrome): next's build of today's site over the published one (it reads every
  school's schedule, so it takes a while), the strict gate, the same one every publish runs, and then the
  preview build, kept as a download on the run for 14 days. A red gate means no preview.
- `python3 tools/preview_rehearse.py` runs the same thing on the Mac first, in a clean copy that holds
  only what a commit would (no data/cache, no alerts/config.json, no Mac-only files), with the published
  site as the Mac last fetched it. Nothing is pushed. `--suites "tools,site data"` runs only some suites;
  `--keep` keeps the copy to look at.
- It goes onto its own address only after the one-time setup below. Until then the workflow stops after
  the download.

## One-time setup (the owner)

**0. A separate organization for the preview (on the web; there's no command for this).** Open
https://github.com/account/organizations/new?plan=free and make a free organization. Any name you like;
these steps call it `PREVIEW_ORG`, so put your name in the first line below. You're its owner, nothing
else changes on your account, and the preview's address becomes `https://PREVIEW_ORG.github.io/...`,
which is a different web address from the real app's.

(If you'd rather use a domain you own instead, skip the organization: the repository can then be under
ThePBain. Set `gh variable set PREVIEW_DOMAIN -R ThePBain/red-dragons-live --body preview.yourdomain`, add
`--domain preview.yourdomain` to step 4, and point the domain at GitHub Pages as GitHub's custom-domain
help describes.)

Then, on the Mac:

```sh
ORG=PREVIEW_ORG          # the organization you just made

# 1. the preview's own repository (GitHub Pages on a free plan needs it public)
gh repo create "$ORG/rink-preview" --public --description "Unlisted preview of the next version"

# 2. a key that can write to that repository only (made here, kept only in GitHub)
ssh-keygen -t ed25519 -N "" -C "next preview deploy" -f /tmp/rink_preview_deploy
gh repo deploy-key add /tmp/rink_preview_deploy.pub -R "$ORG/rink-preview" --allow-write --title "next preview"
gh secret set PREVIEW_DEPLOY_KEY -R ThePBain/red-dragons-live < /tmp/rink_preview_deploy
rm /tmp/rink_preview_deploy /tmp/rink_preview_deploy.pub

# 3. tell the workflow where the preview goes
gh variable set PREVIEW_REPO -R ThePBain/red-dragons-live --body "$ORG/rink-preview"

# 4. the first preview, from the Mac (prints what it will do and where it will be served; --yes does it)
cd ~/rink-tracker-next
python3 tools/preview_publish.py --push "https://github.com/$ORG/rink-preview.git"
python3 tools/preview_publish.py --push "https://github.com/$ORG/rink-preview.git" --yes

# 5. serve it with GitHub Pages
gh api -X POST "repos/$ORG/rink-preview/pages" -f "source[branch]=gh-pages" -f "source[path]=/"
```

The preview's address is then `https://PREVIEW_ORG.github.io/rink-preview/` (in lowercase). After that,
every push to `next` updates it.

To stop deploying, delete the variable: `gh variable delete PREVIEW_REPO -R ThePBain/red-dragons-live`.
