# Git workflow and deployment (branches `develop` → `main`)

The app on the **external Container Server** (`https://apps.agroscope.info`) runs the Docker
image tagged **`latest`**. GitLab CI (`.gitlab-ci.yml`) builds that image from branch **`main`**.
Branch **`develop`** builds the image tagged `devel`, which is only used to check that the build
works.

**Rule: never commit directly on `main`.** Every change goes to `develop` first, and reaches
`main` only through a `--no-ff` merge once the `develop` pipeline has succeeded. Every push to
`main` rebuilds `latest` and redeploys the public app. It is also mirrored to GitHub
(`agroscope-ch/sopra-app`).

## Steps (from IT's instructions, Dec 2026)

```bash
# 1. Get the latest changes and work on develop
git checkout develop
git pull

# 2. Commit and push to develop
git add <files>
git commit -m "..."
git push
```

3. Check that the build succeeds:
   [Pipelines · sopra-app](https://gitlab.agsad.admin.ch/f80821784/sopra-app/-/pipelines)
   (job `build:devel`). If it fails, fix it on `develop` and push again. **Do not merge a
   failing `develop` into `main`.**

```bash
# 4. Merge to main and push (triggers job build:latest → deployment)
git checkout main
git pull
git merge --no-ff develop
git push

# 5. Switch back to develop
git checkout develop
```

## After the merge

- Check that the `build:latest` pipeline on `main` succeeds (same Pipelines page).
- About **10 minutes** after the image is built, the deployment on the external Container
  Server is updated.
- IT receives an email for each update and forwards it.
