# Prop Scout

NBA player prop research app: tonight's props with L5/L10/L15/L20/H2H/season hit rates, streaks,
opponent defense rank, a model over/under chance, a 20-game chart against the line, and a slip that
prices PrizePicks, Underdog, DraftKings and FanDuel entries. Installs on your phone from the browser.

Stats refresh automatically twice a day (about 3 AM and 6 PM Eastern) from NBA.com box scores,
plus ESPN injury reports. Live games are not tracked.

## Set up (about 10 minutes, easiest on a computer)

1. **Make a repo.** On github.com, create a new **public** repository, e.g. `prop-scout`.
2. **Upload the files.** Unzip this folder, then in the repo click *Add file → Upload files* and drag
   in everything, including the `.github` folder (on a Mac, press Cmd+Shift+. to show hidden folders).
   Commit to `main`.
3. **Let the job save data.** *Settings → Actions → General → Workflow permissions* → choose
   **Read and write permissions** → Save.
4. **Load the season.** *Actions* tab → **Update NBA data** → **Run workflow**. The first run
   downloads every box score so far this season and takes roughly 10–15 minutes. Later runs only
   grab new games and finish in a minute or two.
5. **Turn on the site.** *Settings → Pages* → Source: **Deploy from a branch** → Branch `main`,
   folder `/ (root)` → Save. After a minute your app is at
   `https://<your-username>.github.io/prop-scout/`.
6. **Put it on your phone.** Open that link in Safari → Share → **Add to Home Screen**
   (Android: Chrome menu → Install app).

## Optional: real prop lines (DraftKings, FanDuel, PrizePicks, Underdog)

Without this, each prop uses an auto line (the median of the player's last 10 games) and the app
only shows starters and regular rotation players (20+ minutes).

1. Get an API key at the-odds-api.com.
2. Repo *Settings → Secrets and variables → Actions → New repository secret*:
   name `ODDS_API_KEY`, value your key.
3. Lines are pulled on the evening run. Each game costs about 5 credits per run (one per market).
   The free tier (500 credits/month) covers only a few slates, so daily use needs a paid plan.
   To spend fewer credits, add a repository **variable** `ODDS_MARKETS`, e.g.
   `player_points,player_rebounds`.

## Files

- `index.html`: the app
- `scripts/update.py`: the data job (Python standard library only)
- `.github/workflows/update-data.yml`: the schedule
- `data/`: generated stats (`players.json`, `teams.json`, `slate.json`, `injuries.json`,
  `lines.json`, `meta.json`); `data/cache/` keeps raw box scores so they are fetched only once

If a run fails, open it in the Actions tab and copy the log.
