# LittleMatrix Custom Strategy — Telegram Signal Bot

Telegram signal bot — **mobile app না**, Telegram bot। BLUE FISH PRIME
থেকে আলাদা bot, নিজের custom strategy (POI / displacement / BOS /
big wick) দিয়ে signal দেয়।

## এটা কি করে

- **Quotex-এ নিজে login করে না।** BLUE FISH PRIME-এর database
  (littlematrix-db) থেকে ১ মিনিটের candle পড়ে — ওই DB-তেই
  collector/live stream candle জমা করে। আলাদা database লাগে না,
  আলাদা login-ও লাগে না (429-এর risk নাই)।
- **প্রতি ১ মিনিটে** OTC asset scan করে custom strategy চালায়।
- **Signal পেলে chart-সহ photo পাঠায়** — শেষ ৩০টা candle-এর chart,
  signal candle mark করা, dark ash background, খুব হালকা সোজা
  "LITTLE MATRIX" watermark। Caption-টা BLUE FISH PRIME Auto Live-এর
  মতোই — প্রত্যেক line-এর মাঝে blank line, নিচে @LittleMatrix।
- **Result পাঠায়:** expiry মিনিট পরে exit candle দিয়ে WIN / LOSS /
  DOJI ঠিক করে। LOSS হলে পরের candle দিয়ে MTG1 recovery check করে
  (MTG1 WIN / MTG1 LOSS)।
- **Confidence %** — একই setup-এর past win rate থেকে; history কম
  থাকলে "Confidence : —" দেখায়, কখনো বানানো number দেয় না।

## /start-এর পর expiry choice

/start করার পরেই bot জিজ্ঞেস করে — **৩ মিনিটের trade নাকি ৫ মিনিটের**,
দুটো button দিয়ে। Choice user প্রতি save থাকে; ওই user-এর সব signal
ওই expiry দিয়েই আসে। পরে বদলাতে চাইলে /expiry দাও, বা dashboard-এর
"🔄 Expiry বদলান" button।

## Command

| Command | কাজ |
|---|---|
| /start | Register + expiry choice (৩ / ৫ মিনিট) |
| /expiry | Expiry বদলান |
| /status | Last scan, আজকের signal, expiry, Auto Live on/off |
| /stop | Auto Live বন্ধ |
| /resume | Auto Live চালু |

## Strategy v1 (আলোচনা অনুযায়ী)

Analysis ১ মিনিটের candle দিয়ে, entry ৩ বা ৫ মিনিটের জন্য (user-এর
choice)। নিয়ম:

- Swing high/low + HH/HL বা LL/LH structure।
- Displacement = শেষ ৩-৪টা candle একদিকে, body আগের ৪-৫টা
  candle-এর average body-র চেয়ে একটু বড়।
- BOS = displacement candle-এর body আগের swing ভেঙেছে।
- POI/OB = displacement-এর ঠিক আগের উল্টো candle; zone = ওই
  candle-এর high থেকে low।
- PUT: POI break + ৩-৪টা displacement candle নিচে + reverse point;
  অথবা big-wick touch/sweep/breakout + big move নিচে; অথবা OB
  respect না করলে reverse OB/SD; অথবা saturation break নিচে; অথবা
  creeping breakout (ধীর move, তারপর বড় move)।
- CALL: ঠিক উল্টোটা।
- Signal দেবে না যখন: displacement নাই, BOS হয় নাই, POI আগেই
  touch হয়ে গেছে (mitigated), কোনো confirmation নাই।

**v1 — পরে refine হবে:** পরের class-গুলো analyse হলে rule আরো
ঠিক হবে। `custombot/strategy.py`-এর শুরুতে v1 approximation
লেখা আছে।

## Signal chart-এ যা আঁকা হয় (mentor-এর মতো)

Signal-এর সাথে যে chart photo যায়, তাতে strategy-র সবকিছু আঁকা
থাকে — শুধু candle না:

- **POI/OB zone** — হালকা teal রঙের rectangle, POI candle-এর
  high থেকে low, POI candle থেকে signal candle পর্যন্ত।
- **Trend line** — swing থেকে আঁকা পাতলা amber line।
- **Swing high/low** — swing high-এ amber dot, swing low-এ নীল
  dot, সাথে ছোট horizontal tick।
- **Displacement candle** — ৩-৪টা breaking candle-এর body-তে
  সাদা border।
- **Signal candle** — WIN হলে সবুজ tick, LOSS হলে লাল cross।
- LITTLE MATRIX watermark আগের মতোই খুব হালকা, সোজা।

## Limit

- এক asset-এ ৫ মিনিটে max ১ signal।
- ঘণ্টায় মোট max ৬ signal (MAX_SIGNALS_PER_HOUR দিয়ে বদলানো যায়)।

## Local-এ চালানো (testing)

```bash
cd littlematrix-custom-bot
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env   # TELEGRAM_BOT_TOKEN বসাও (নতুন bot-এর token)
.venv/bin/python -m pytest tests/ -q   # 36 test
.venv/bin/python -m custombot.main     # WEBHOOK_URL খালি থাকলে polling mode
```

Local-এ DATABASE_URL খালি রাখলে SQLite file (`data/bot.db`) use
হবে — candle না থাকলে signal আসবে না, এটাই স্বাভাবিক। আসল DB-র
signal দেখতে DATABASE_URL-এ littlematrix-db-র URL বসাও।

## Render-এ deploy (Saiful করবে)

1. এই folder-টা GitHub-এ **নতুন repo**-তে push করো (`.env` / `data/`
   কখনো না)।
2. BotFather থেকে এই bot-এর জন্য **নতুন token** নাও (BLUE FISH
   PRIME-এর token না)।
3. Render → New → Blueprint → repo বাছো →
   `littlematrix-custom-bot` service তৈরি হবে।
4. Dashboard → Environment-এ বসাও:
   - `TELEGRAM_BOT_TOKEN` = নতুন bot-এর token
   - `DATABASE_URL` = littlematrix-db-র External Database URL
   - `WEBHOOK_URL` = `https://littlematrix-custom-bot.onrender.com`
     (শেষে `/telegram` লিখো না — bot নিজে যোগ করে)
5. Deploy করো। Deploy হলে Telegram-এ bot-কে /start দাও —
   expiry choice (৩ / ৫ মিনিট) আসলেই bot চলছে।
6. ২৪/৭-এর জন্য plan free → starter (~$7/month); free plan
   ঘুমিয়ে গেলে ১ মিনিটের scan থামবে।

**Deploy করা হয়নি, GitHub-এ push করা হয়নি — Saiful নিজে করবে।**

## এখনো খোলা প্রশ্ন

- Big-wick-এর সংখ্যা: v1-তে wick ≥ 2× body এবং ≥ 40% range ধরা
  হয়েছে — এখনো ঠিক করা হয়নি।
- Saturation / creeping breakout: v1 approximation — পরের class-এর
  video দেখে refine করতে হবে।
- Reverse OB/SD: v1-তে POI-break displacement হিসেবে ধরা হয়।
- Premium / paid user gating এই bot-এ এখনো নাই — সব user-ই signal
  পাবে (BLUE FISH PRIME-এর মতো free/premium limit এখনো যোগ হয়নি)।
- কোন asset-গুলো scan হবে — এখন OTC asset-ই scan হয় (DB-তে
  candle থাকলে); asset list filter এখনো যোগ হয়নি।
