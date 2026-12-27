# Block Blast leaderboard

The Android app shares a chosen display name and the highest completed Classic score after the player joins. The server returns the top 50 scores and the signed-in installation’s own rank. Scores only increase for an installation, ties use the time the score was reached, and leaving removes the public entry. The app retries unpublished personal bests when it next opens or refreshes the rankings.

Scores are reported by the game client. The server checks the request, score range and installation token. It does not validate a round by replaying it, so this is suitable for casual rankings.

## Run locally

```powershell
python leaderboard/server.py
curl.exe http://127.0.0.1:8080/healthz
python -m unittest discover -s leaderboard -p "test_*.py"
```

## Host the shared leaderboard

On Render, use this directory as the root of a backend-only repository. The included
`render.yaml` defines a Starter web service in Singapore, a 1 GB persistent disk and the health
check. Review the service and disk charges in Render before applying the Blueprint.

### Other Docker hosts

Run one replica with a persistent local SQLite volume behind a public HTTPS reverse proxy. Apply request rate limits at the proxy and keep authorization headers out of its access logs. Use the same endpoint for all distributed builds.

```sh
docker build -t block-blast-leaderboard leaderboard
docker run -d --name block-blast-leaderboard -p 127.0.0.1:8080:8080 \
  -v block-blast-rankings:/data block-blast-leaderboard
```

Point the HTTPS proxy at port 8080, then build the APK with the live URL.

```sh
gradle :app:assembleDebug -PleaderboardUrl=https://scores.example.com
```

Without a URL the Ranks screen shows that the leaderboard is unavailable in the build. All game modes work offline.
