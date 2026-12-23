# Setup guide (no coding needed)

You only do this once. It takes about 10 minutes, and everything is done in your web browser.
Your app address will be:

**https://buildnshipnadjust.github.io/chart-scanner/**

---

## Step 1: Get a free CoinGecko key

The crypto list comes from CoinGecko. Their free "Demo" plan is enough (the scanner uses a few hundred of the 10,000 free calls per month).

1. Go to <https://www.coingecko.com/en/api/pricing> and click **Create Demo Account** under the free *Demo* plan.
2. Sign up and confirm your email.
3. Open the **Developer Dashboard**, click **+ Add New Key**, give it any name, and copy the key (it starts with `CG-`).

## Step 2: Save the key in GitHub (as a secret)

Secrets are hidden. They are never shown in the app or in the code.

1. Open your repo: <https://github.com/Buildnshipnadjust/chart-scanner>
2. Click **Settings** (top menu) → **Secrets and variables** (left menu) → **Actions**.
3. Click **New repository secret**.
4. Name: `COINGECKO_API_KEY` Secret: paste your key. Click **Add secret**.

## Step 3: Turn on GitHub Pages (the app's web address)

1. In the repo, click **Settings** → **Pages** (left menu).
2. Under **Build and deployment** → **Source**, choose **GitHub Actions**.

That's all. There is nothing else to fill in on that page.

## Step 4: Make sure Actions are on

1. Click the **Actions** tab at the top of the repo.
2. If you see a green button saying *"I understand my workflows, go ahead and enable them"*, click it.

## Step 5: Run the first scan by hand (to test)

1. **Actions** tab → click **Market scan** in the left list.
2. Click the **Run workflow** button on the right → leave it on **both** → click the green **Run workflow**.
3. Wait about 10 to 20 minutes. A yellow dot means it is running, a green check means it worked.
4. Open **https://buildnshipnadjust.github.io/chart-scanner/** and you should see results.

After this, it runs by itself:
* **Stocks:** about every hour while the US market is open (roughly 16:00 to 22:00 Central European time), marked
  *Intraday* in the app because today's candle is still forming, plus a final scan after the close
  (from about 22:20 Central European time). Alerts are only sent from the final scan.
* **Crypto:** about every 4 hours.
* No new stock scans on Saturday and Sunday: the US market is closed, so Friday's final scan stays on screen.

GitHub often starts scheduled runs late or skips some, so the workflow checks in every 30 minutes and the scanner
decides what is due. A check with nothing to do takes under a minute.

## Step 6: Install the app on your Android phone

1. Open **Chrome** on your phone and go to **https://buildnshipnadjust.github.io/chart-scanner/**
2. Tap the **⋮** menu (top right) → **Add to Home screen** (or **Install app**) → **Install**.
3. The *Scanner* icon now sits on your home screen and opens full-screen like a normal app.

## Using the app

* The **Global** tab has ETFs (countries, sectors, leveraged), indices and Korean stocks. Use the menu next to the
  search box to pick a group. It updates about hourly while the US or Korean market is open, and after each closes.
* Tap an asset to open its chart. Use **Daily / Weekly / Monthly** to switch candle size. Signal drawings (divergence
  lines, broken levels, markers) are shown on the **Daily** chart.
* **⟋ Divergence** in the filter row lists assets with a fresh RSI divergence.
* **Ask Claude why** opens Claude with the chart's signals, key numbers and recent prices filled in, so you can ask
  follow-up questions. It works with a free Claude account. If the question doesn't appear, use **Copy question**
  and paste it into the Claude app.

---

## Optional: push alerts for new Strong signals

You get one message per scan listing assets that *just* became **Strong Bullish** or **Strong Bearish**.

### Option A: ntfy (easiest, free, no account)

1. Install the **ntfy** app from the Google Play Store.
2. Make up a long, random topic name that nobody can guess, for example `scanner-k7q2m9x4p1`.
   (Anyone who knows the name can read the alerts, so don't use something simple.)
3. In the ntfy app tap **+**, enter the topic name, and tap **Subscribe**.
4. In GitHub add a secret (as in Step 2) named `NTFY_TOPIC` with that same topic name.

### Option B: Telegram

1. In Telegram, message **@BotFather**, send `/newbot`, and follow the steps. Copy the **token** it gives you.
2. Send any message to your new bot.
3. Open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` in a browser and find `"chat":{"id":123456789`. That number is your chat id.
4. Add two GitHub secrets: `TELEGRAM_BOT_TOKEN` (the token) and `TELEGRAM_CHAT_ID` (the number).

## Optional: Stooq backup for stock prices

If Yahoo Finance blocks GitHub's servers, the scanner can fall back to Stooq, but since 2026 Stooq needs a free key.
Get one at <https://stooq.com/q/d/?s=spy.us&get_apikey> and save it as a secret named `STOOQ_API_KEY`.
Without it, the scanner retries Yahoo and otherwise shows the last saved prices for that stock (marked "old data").

---

## Changing the rules

All rules and weights live in **`config.yaml`**. To change them:

1. Open `config.yaml` in the repo and click the ✏️ pencil icon.
2. Change a number (each line has a comment explaining it).
3. Click **Commit changes**. The next scan uses the new values.

To add or remove an ETF, index or Korean stock, edit the list under **`global:`** in the same file. Copy a line and
change the ticker to the one shown on finance.yahoo.com.

## Troubleshooting

| Problem | Fix |
|---|---|
| The app says "No data yet" | Run Step 5 and wait for the green check. |
| The run failed with a red ✗ | Click the run → click the failed step to read the error. Usually the CoinGecko key is missing or mistyped (Step 2). |
| Run fails at "Save results" with a permission error | **Settings → Actions → General → Workflow permissions** → choose **Read and write permissions** → Save. |
| The publish step fails | Check that Pages is set to **GitHub Actions** (Step 3). |
| Some stocks show "old data" | Yahoo refused some downloads that day. They update on the next run. |
| A coin shows a line instead of candles | No free exchange (Kraken or Coinbase) lists it, so only daily closing prices are available. Its signals still work. |
| The schedule stopped | GitHub pauses schedules after 60 days with no activity. Each scan commits results, which counts as activity, so this shouldn't happen. If it does, open **Actions → Market scan** and click **Enable workflow**. |
| The app looks outdated after an update | Close the app fully and reopen it, or pull down to refresh. |

---

⚠️ **Not financial advice.** This tool shows automated technical signals for education only.
