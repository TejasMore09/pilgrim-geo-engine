# Deploy

Three parts, all on free plans: the weekly run on GitHub Actions, the API on Render, the dashboard on Vercel.

## 1. Weekly run (GitHub Actions)

1. In the GitHub repo, open **Settings → Secrets and variables → Actions → New repository secret** and add
   `GOOGLE_API_KEY`, `GROQ_API_KEY`, `YOUTUBE_API_KEY` and `DATABASE_URL`.
2. Push to `main`. The schedule in `.github/workflows/weekly.yml` is now active.
3. Open **Actions → Weekly run → Run workflow** to try it once by hand.

## 2. API (Render)

1. Create two tokens:
   - `ADMIN_TOKEN`: any long random string, for example from `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
   - `GH_DISPATCH_TOKEN`: **GitHub → Settings → Developer settings → Fine-grained tokens**. Limit it to this
     repository, with **Actions: Read and write** and nothing else.
2. In Render, choose **New → Blueprint**, pick this repository, and fill in the values it asks for.
   Use `http://localhost:3000` for `WEB_ORIGIN` until the dashboard has an address.
3. Check that `https://<your-api>.onrender.com/health` returns `"status": "ok"`.

The free plan sleeps after 15 minutes without traffic, and the next request takes up to a minute.

## 3. Dashboard (Vercel)

1. In Vercel, import this repository and set **Root Directory** to `web`.
2. Add `NEXT_PUBLIC_API_URL` with the Render address, without a slash at the end.
3. After the first deploy, set `WEB_ORIGIN` in Render to the Vercel address.
