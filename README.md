# IBPS Job Alerts — Fully Automated Portal

A free, zero-server, **Sarkari Job Alerts–style** website dedicated to **IBPS** (`ibps.in`) recruitment updates — **100% automated with GitHub Actions + GitHub Pages**.

Every **2 hours**, GitHub Actions automatically:
1. Checks official **`ibps.in`** pages (and dynamically discovers active CRP cycles like `CRP PO/MT-XVI`, `CRP CSA-XVI`, `CRP RRBs-XV`, `CRP SPL-XVI` — no manual edits needed when new cycles launch!).
2. Also checks the **IBPS WordPress REST API** and an optional **Google News RSS fallback** (clearly tagged as *Press Alert* vs *Official*) so your site never goes stale if `ibps.in` temporarily rate-limits cloud IPs.
3. Categorizes every update into **4 classic boards**:
   - **Results & Scorecards** (`results`)
   - **Admit Card & Call Letter** (`admit-card`)
   - **Latest Jobs & Notifications** (`latest-jobs`)
   - **Important Notices & Calendar** (`important-notices`)
4. Deduplicates items, preserves original discovery dates (for accurate `NEW` badges), and generates:
   - `data/updates.json` (structured API/dataset)
   - `data/feed.xml` (standard RSS 2.0 feed)
   - `data/status.json` (live automation heartbeat & source health)
5. Commits `data/updates.json` & `data/feed.xml` **only when new updates arrive** (zero commit spam!), pushes optional **Telegram alerts**, and deploys the live site to **GitHub Pages**.

---

## One-Time Setup (3 Minutes)

1. Push this repository to GitHub on branch `main`.
2. Go to **Repository → Settings → Pages**:
   - Under **Build and deployment → Source**, choose **GitHub Actions**.
3. Go to **Repository → Settings → Actions → General**:
   - Under **Workflow permissions**, select **Read and write permissions** → **Save**.
4. Go to **Actions → Auto-Update IBPS Jobs & Deploy Pages → Run workflow** once to trigger your first live scrape and publish immediately!

Your website will be live at:
`https://<your-username>.github.io/<repo-name>/`

---

## Optional: Instant Free Telegram Channel Alerts

Want every new IBPS result, admit card, and notification pushed to your Telegram channel automatically?
1. Create a bot with **@BotFather** and copy the token.
2. Add the bot as an Admin in your Telegram channel (or copy your personal chat ID).
3. Go to **Repository → Settings → Secrets and variables → Actions** and add:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`

The existing workflow detects these secrets automatically and sends formatted HTML alerts whenever new IBPS updates are found!

---

## Local Testing

```bash
# Run scraper unit tests (offline)
python3 -m unittest discover -s scraper -p "test_*.py" -v

# Regenerate RSS feed from data/updates.json
python3 scraper/fetch_ibps.py --only-rss-gen --data-dir data

# Preview website locally
python3 -m http.server 8080
```

---

## Project Structure

```text
.
├── .github/workflows/update-ibps.yml   # Runs every 2 hours (cron: 17 */2 * * *)
├── scraper/
│   ├── fetch_ibps.py                   # Zero-dependency stdlib IBPS scraper & categorizer
│   ├── test_scraper.py                 # Offline unit tests
│   └── requirements.txt                # Note: zero external packages needed
├── data/
│   ├── updates.json                    # Categorized updates database
│   ├── feed.xml                        # Auto-generated RSS 2.0 feed
│   └── status.json                     # Live automation status & health log
├── index.html                          # Semantic HTML5 Sarkari-style portal
├── styles.css                          # Responsive, high-contrast design system
├── app.js                              # Dynamic rendering, search, filters, bookmarks
└── .nojekyll                           # Serves static files cleanly on GitHub Pages
```

> **Disclaimer:** This is an independent, unofficial tracker that aggregates links from official `ibps.in` portals for convenience. Always verify official notifications, exam dates, fees, and results directly on [www.ibps.in](https://www.ibps.in/).
