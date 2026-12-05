# Protecting main and gh-pages

Today neither branch is protected (GitHub answers "Branch not protected"), so a mistaken or misbehaving
job could force-push over the published site or delete a branch. These commands turn on the one
protection that can't get in the way of publishing or the goal alerts: no force pushes and no deleting
the branch. Nothing else is required (no pull requests, no status checks), because the cloud job and the
Mac push straight to both branches many times a day.

Run on the Mac, in Terminal (it needs the owner's `gh` login, which can change repository settings):

```sh
for b in main gh-pages; do
  gh api -X PUT "repos/ThePBain/red-dragons-live/branches/$b/protection" --input - <<'EOF'
{"required_status_checks": null, "enforce_admins": false, "required_pull_request_reviews": null,
 "restrictions": null, "allow_force_pushes": false, "allow_deletions": false}
EOF
done
```

Check it took:

```sh
for b in main gh-pages; do
  gh api "repos/ThePBain/red-dragons-live/branches/$b/protection" \
    --jq "{branch: \"$b\", force_pushes: .allow_force_pushes.enabled, deletions: .allow_deletions.enabled, admins_bound: .enforce_admins.enabled}"
done
```

Expected: `force_pushes: false`, `deletions: false`, `admins_bound: false` for both.

Why `enforce_admins` is false: `tools/squash_pages.py --yes` shrinks gh-pages's history with a guarded
force push, run by you. As the repository's admin you aren't bound by these rules, so it keeps working.
GitHub's jobs (the season update, the alert job, the rollback job) are not admins, so the rules hold for
them. If a squash is ever refused with "protected branch hook declined", turn force pushes on for that one
run (`"allow_force_pushes": true` in the command above, for gh-pages only), then run the command again
as written.

To remove the protection entirely:

```sh
gh api -X DELETE repos/ThePBain/red-dragons-live/branches/main/protection
gh api -X DELETE repos/ThePBain/red-dragons-live/branches/gh-pages/protection
```
