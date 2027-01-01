# F-NJT · Fix NJ Transit

**[f-njt.com](https://f-njt.com/)** · An independent commute outlook for NJ Transit’s Morris & Essex Line, covering the Dover Main Line and Gladstone Branch.

F-NJT combines a three-weekday weather-based disruption score, recent NJ Transit departure boards and advisories, and possible post-cancellation crowding. GitHub Pages hosts the static dashboard. GitHub Actions polls the rail sources, commits a lightweight history, and publishes the site. The browser fetches NOAA/NWS weather directly.

## Five-minute launch checklist

Allow additional time for NJ Transit developer approval, the first workflow run, and DNS and TLS provisioning.

1. **Push the bundle.** Create an empty public GitHub repository named `f-njt` with no starter README. Extract the ZIP. Open a terminal in the extracted directory containing `index.html` and run the following. Replace `YOUR-ACCOUNT` with the repository owner. For an existing repository, copy the four files into its working tree at the same paths and commit and push to its default branch.

   ```sh
   git init -b main
   git add -- index.html README.md build_live_status.py .github/workflows/poll.yml
   git commit -m "Launch F-NJT"
   git remote add origin https://github.com/YOUR-ACCOUNT/f-njt.git
   git push -u origin main
   ```

2. **Enable GitHub Pages.** In the repository, open **Settings → Pages → Build and deployment → Source** and choose **GitHub Actions**. The included workflow publishes the site. Branch publishing does not rebuild Pages from commits made with the workflow token. Allow the workflow’s `contents: write` permission and direct pushes to the default branch under any applicable repository rules. [GitHub Pages publishing source](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

3. **Add RailData access.** Request production RailData access in the NJ Transit developer portal. Once approved, open **Settings → Secrets and variables → Actions → New repository secret** and add `NJT_USERNAME` and `NJT_PASSWORD`. You can launch the weather outlook while approval is pending. The legacy RSS URL is tried independently. You can set the repository **variable** `NJT_RSS_URL` if you have a confirmed replacement RSS URL. [NJ Transit RailData](https://developer.njtransit.com/registration/appdoc?app=RailData)

4. **Run and verify.** Open **Actions → F-NJT rail poll and Pages publish → Run workflow**, select the default branch, and click **Run workflow**. Open the completed run and check that both `poll` and `deploy` succeeded. In **Code**, open `telemetry_log.csv` and `status.json` to confirm a new poll ID and timestamp. In the poll step, check for `RailData: ok (DO|SM|NY|HB)` after adding the secrets. Open the deployment URL and its `/status.json` relative to the site root. The served poll ID should match the repository snapshot. On the dashboard, check a forecast card, both branch buttons, and the rail and advisory feed labels. Rerunning the same Actions run keeps its original telemetry row. Use **Run workflow** again for a new sample.

5. **Connect the domain.** Verify `f-njt.com` in the owning GitHub account’s **Settings → Pages** using GitHub’s TXT record. In the repository’s **Settings → Pages → Custom domain**, enter `f-njt.com` and save. At your registrar or DNS provider, set these records. Replace conflicting records for the same host and keep unrelated records such as MX and TXT.

   | Host | Type | Value |
   |---|---|---|
   | `@` | A | `185.199.108.153` |
   | `@` | A | `185.199.109.153` |
   | `@` | A | `185.199.110.153` |
   | `@` | A | `185.199.111.153` |
   | `www` (optional) | CNAME | `YOUR-ACCOUNT.github.io` |

   Wait for the Pages DNS check and select **Enforce HTTPS** when available. Open `https://f-njt.com/` and `https://f-njt.com/status.json`. On Windows, `Resolve-DnsName f-njt.com -Type A` should return the four IPs above. DNS propagation and HTTPS setup can take up to 24 hours. The Pages settings hold the custom domain for this Actions deployment. [Verify the domain](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/verifying-your-custom-domain-for-github-pages) · [Configure apex DNS and HTTPS](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/managing-a-custom-domain-for-your-github-pages-site)

## Files and operating behavior

| Repository path | Purpose |
|---|---|
| `index.html` | Single-page dashboard with inline CSS and JavaScript. Uses the full NWS hourly feed to reach the third weekday after a weekend. |
| `build_live_status.py` | Polls NJ Transit and collects a compact weather feature window for the log. Requires Python 3.11, Requests and an IANA time zone database. GitHub’s Ubuntu runner supplies the time zone database. |
| `.github/workflows/poll.yml` | Runs at :00, :15, :30 and :45 during 5:00–9:45 a.m. and 3:00–7:45 p.m. Eastern, Monday–Friday, plus manual runs. GitHub scheduling can be delayed. |
| `status.json` and `telemetry_log.csv` | Created on the first poll. Both are committed together. The website package contains only `index.html` and `status.json`. The CSV is visible to readers of a public repository. |

The workflow serializes polls and deploys, rebases on ordinary upstream changes, and retries a rejected push. It stops if an intervening edit overlaps the generated files. After editing the dashboard, use a fresh manual run to publish immediately. [GitHub Actions scheduling](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

The dashboard continues loading weather when the rail feed is missing, and loads rail data independently when NWS fails. Missing and malformed snapshots have visible messages. Rail snapshots older than 45 minutes are marked out of date and their alerts are hidden. This commonly happens between scheduled windows. The first poll may publish an unavailable feed state if an upstream source is down. Check the poll logs and official NJ Transit links when a station or feed is unavailable.

## Rail snapshot and crowding

RailData requests the next 19 departures for Dover (`DO`), Summit (`SM`), New York Penn (`NY`), and Hoboken (`HB`). Per-station coverage identifies partial results. The app flags an explicit cancellation or a reported delay of at least six minutes on monitored boards. The branch mapping uses line identifiers and a Gladstone destination or train-number fallback. Board limits and missing status fields can leave gaps, especially where several lines share a terminal.

A cancellation in a weekday commute window can flag the next usable future departure at the same station, on the same inferred branch, to the same destination, within 60 minutes. Matching destinations is a conservative proxy for direction and can miss trains serving a compatible subset of the route. Consecutive cancellations can result in one warning on the survivor. The **1.7×–2.0× usual demand** range is the starter’s crowding heuristic. Occupancy and boarding dwell times are unmeasured by this release.

The poller attempts the starter RSS endpoint and reads corridor-related messages bundled with the RailData station boards. RSS candidates must have a publication date within seven days. Advisory messages are classified as equipment/mechanical, signal/switch/wire, Amtrak/Portal/tunnel, weather/downed tree, slippery rail, police/trespasser/medical, or general. This is keyword classification of reported text. Source coverage and the official NJ Transit alerts link are shown on the dashboard.

## Sources and provenance

| Source | Owner | Use |
|---|---|---|
| [RailData](https://developer.njtransit.com/registration/appdoc?app=RailData), [production API schema](https://raildata.njtransit.com/swagger/RailData/swagger.json), [RSS feed](https://www.njtransit.com/rss/RailAdvisories_feed.xml) and [travel alerts](https://www.njtransit.com/travel-alerts-to) | New Jersey Transit Corporation | Production departure boards and station messages. The production API schema and public RSS feed responded during launch validation. Authenticated board access requires approved credentials. |
| [Historical performance downloads](https://www.njtransit.com/performance-data-download) | New Jersey Transit Corporation | Historical source listed by the starter. Future model work can cross-check labels against original extracts. |
| [NJT Tracker report card](https://njttracker.com/status/nj-transit-report-card), [njt.live](https://njt.live/) and [njtranshit.com](https://njtranshit.com/) | Independent projects | Report-card and incident references listed by the starter. The dashboard and poller do not fetch from them. |
| [NWS API](https://www.weather.gov/documentation/services-web-api) and [Morristown point lookup](https://api.weather.gov/points/40.7968,-74.4815) | NOAA / National Weather Service | The point lookup maps Morristown to `PHI/67,120`, which both the dashboard and poller use. The starter’s `OKX/53,68` grid is east of the corridor. One grid represents the corridor as an approximation. |
| [WeatherSpark](https://weatherspark.com/) and the `KEWR` and `KMMU` stations | WeatherSpark and weather observing networks | Historical-weather references named in the starter. The bundle contains no original station extracts or weather-to-incident joins. |

Review [NJ Transit’s developer terms](https://developer.njtransit.com/terms/) when enabling an approved feed. The published site identifies F-NJT as independent and shows the poll time because rail snapshots may be delayed.

## Q4 2026 baseline and model

The table and OLS fit below come from the submitted starter README. The bundle included no underlying rows, model script, or validation split. Treat these as reported starter figures pending verification against published exports and raw data. The dashboard presents a model score on a 100-point scale. Future cancellation and delay labels come from archived observations and need separate validation.

| Metric | M&E Dover Main (Oct 2026) | M&E Dover Main (Nov 2026) | Gladstone Branch (Oct 2026) | Gladstone Branch (Nov 2026) | Dec 2026 Verified Events (Through Dec 30) |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Overall On-Time Performance (OTP)** | 76.3% (Grade D) | 76.1% (Grade D) | 69.0% (Grade F) | 74.6% (Grade F) | Full-month Dec grade closes Jan 2027 |
| **Overall Disruption Rate ($P_{\text{disrupt}}$)** | **23.7%** | **23.9%** | **31.0%** | **25.4%** | Driven by Dec 15, Dec 24, Dec 28 storms |
| **Rush-Hour OTP (6–9 AM, 4–7 PM)** | 82.1% | 79.2% | 68.8% | 72.2% | Modified holiday schedules Dec 28–Jan 3 |
| **Trains Canceled (Count / Rate)** | 74 / 2,914 (**2.54%**) | 119 / 2,598 (**4.58%**) | 29 / 1,166 (**2.49%**) | 46 / 1,279 (**3.60%**) | Dec 28 Gladstone suspended Stirling–Gladstone |
| **Worst Single Delay Event** | 55 min (Train 6613) | 94 min (Train 881) | 72 min (Train 435) | 103 min (Train 6431) | **Dec 28:** Up to 45–60+ min & bus bridge |

### Starter OLS coefficients and dashboard scoring

The starter reports 16 operational/weather regimes and an in-sample $R^2$ of 0.9853.

$$
\begin{aligned}
\mathrm{Score} =\;&10.2707 + 11.2627\,\mathrm{Rain}_{\mathrm{in}} + 0.8616\,\mathrm{Wind}_{\mathrm{mph}}\\
&+ 8.4632\,\mathrm{Gladstone} + 3.9139\,\mathrm{TrackWork} - 0.52\,\mathrm{RushHour}\\
&+ \mathrm{LagPenalty} + \mathrm{LeafPenalty}
\end{aligned}
$$

- **Weather window.** Cards cover the next three Monday–Friday dates in Eastern time, including today while hours remain before 8 p.m. Weekday holidays follow the same calendar rule. The score uses the maximum sustained wind and peak heuristic precipitation proxy across the available 5 a.m.–8 p.m. window. It suppresses a score if any remaining hour in that window is missing. The dashboard fixes the starter’s separate rush-hour indicator at zero for daily cards. The rider controls the track-work term.
- **Precipitation proxy.** For NWS precipitation probability $p$ expressed as a fraction, heavy rain or thunderstorms use $1.25\max(p,0.7)$, rain/showers/wintry/snow use $0.55\max(p,0.4)$, drizzle uses $0.15p$, and other forecast text uses zero. These inch-scale proxy values retain the starter’s coefficient units. They are derived from forecast text and probability.
- **Prior-day wet-soil lag.** When the preceding Eastern calendar day’s peak precipitation proxy is at least 0.50 in and current sustained wind is at least 15 mph, add $\min(14,0.35\times\mathrm{prior\ rain}\times\mathrm{wind})$. The prior calendar day can be a weekend and can span 23, 24, or 25 hours. Incomplete prior-day coverage omits this term and is shown when wind meets the threshold. The hourly endpoint generally omits past hours, so the lag term has limited coverage for today and tomorrow.
- **Slippery rail.** From Oct 1 through Dec 10 inclusive, add 5.5 points for Dover or 7.5 for Gladstone when the precipitation proxy exceeds 0.05 in.
- **Display.** Scores are clamped to 5–95, rounded, and grouped as low below 25, elevated from 25–41, and high from 42. Live train flags are displayed separately. The score has no currently verified probability calibration.

## Telemetry for future training

Each distinct GitHub run appends one CSV row. Retries with the same `GITHUB_RUN_ID` keep the first saved row and skip repolling once both generated files exist. Local invocations deduplicate within a UTC 15-minute bucket. Each CSV row includes:

- UTC and Eastern timestamps, trigger, commute window and leaf-season flag.
- RailData, RSS, station-message and NWS status, station coverage, and advisory counts by category.
- NWS issue time, number of overlapping hourly periods, peak sustained wind and peak precipitation probability in the next six hours. Weather values can summarize partial coverage.
- Per-branch board row counts, rows with a delay value or explicit cancellation, cancellations, delays of six minutes or more, and modeled crowding flags. Every train can appear at multiple stations and in multiple snapshots. These are board observations, and delay values at polling time can change.

Blank rail counts indicate unavailable RailData. With partial coverage, counts reflect the successful boards only. A zero cancellation count has meaning only alongside board coverage and row counts. Keep UTC ordering and create future outcome windows within the scheduled coverage. Use earlier weather and rail observations for features and later observations or verified schedule records for labels. Exclude the outcome window’s own counts from features, and evaluate on later dates with a gap between training and test windows. Aggregate snapshots support a branch-level classifier. Train-level prediction and occupancy validation require additional labeled records.

