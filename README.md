# Grocery Price Bot

A personal WhatsApp bot that compares grocery prices across Zepto, Blinkit, and Swiggy Instamart, then tells you which platform is cheapest for your full cart.

## 1. What this bot does

You send a list like *"milk 500ml, bread, eggs"* to your own WhatsApp. The bot looks up each item live on Zepto, Blinkit and Swiggy Instamart for your delivery address, and replies with the three cheapest options per item (price, link, rating) plus the single platform with the cheapest total cart. It is a comparison tool only — you click the links yourself to place an order.

## 2. What you need before starting

- A laptop (Mac, Windows, or Linux) you can leave running while you use the bot.
- WhatsApp installed on your phone — the bot connects to your own account using WhatsApp's *Linked Devices* feature, just like WhatsApp Web.
- A free Gemini API key. Get one at https://aistudio.google.com/apikey (sign in with a Google account, click *Create API key*, copy the long string).
- About 15 minutes for the first-time setup.

## 3. One-time setup

Open a terminal (Terminal on Mac/Linux, PowerShell on Windows) and run each command below. The `$` is not part of the command — it just marks where you type.

1. **Install Python 3.11 or newer.** Download from https://www.python.org/downloads/ and run the installer. On Mac/Linux you can verify by running:
   ```
   $ python3 --version
   ```
2. **Install Node.js (the LTS version).** Download from https://nodejs.org and run the installer. Verify:
   ```
   $ node --version
   ```
3. **Install the Python packages used by the bot.**
   ```
   $ cd grocery-bot
   $ pip install -r requirements.txt
   ```
4. **Install the WhatsApp bridge's Node packages.**
   ```
   $ cd whatsapp_bridge
   $ npm install
   $ cd ..
   ```
5. **Install the headless browser the bot uses to read prices.**
   ```
   $ playwright install chromium
   ```
6. **Create your config file from the template.**
   ```
   $ cp .env.example .env
   ```
   Now open `.env` in any text editor and paste your Gemini key in place of `your-gemini-api-key-here`. Save the file.

## 4. First run

From the `grocery-bot` folder run:

```
$ python bot.py
```

A QR code will appear in the terminal. On your phone:

1. Open WhatsApp.
2. Tap *Settings* → *Linked Devices* → *Link a Device*.
3. Point your phone's camera at the QR code in the terminal.

The terminal will say `WhatsApp client ready.` once linked. Now open WhatsApp on your phone and use the "Message Yourself" chat (or message your own number from another phone) to talk to the bot.

## 5. How to use

### Example A — simple list, no clarifying questions

```
You:  amul taaza toned milk 500ml, britannia brown bread 400g, eggs
Bot:  Got it. Comparing prices on Zepto, Blinkit, Instamart for delivery
      to 201301. This takes 1–2 mins.
Bot:  *Price comparison for 201301*
      *1. amul taaza toned milk 500ml*
      Zepto — ₹27 | 4.5★ | https://...
      Blinkit — ₹28 | 4.4★ | https://...
      Swiggy Instamart — ₹29 | (no rating) | https://...
      ...
      ────────
      *Cheapest cart: Zepto — ₹118*
```

### Example B — ambiguous items, with clarification round-trip

```
You:  milk, bread, biscuits
Bot:  For better matches: (1) milk — toned, full cream, or skimmed?
      (2) bread — white, brown, or atta? (3) biscuits — any brand or
      type preference?
You:  toned, brown, parle-g
Bot:  Got it. Comparing prices on Zepto, Blinkit, Instamart for delivery
      to 201301. This takes 1–2 mins.
Bot:  *Price comparison for 201301*
      ...
```

### Example C — updating the address

```
You:  /address
Bot:  Current address: A-12 Sector 18 Noida 201301
      Pincode: 201301

You:  /address Flat 904 Prestige Falcon City Bangalore 560078
Bot:  Saved. Pincode: 560078. Use /address to view or replace.
```

## 6. Common problems and fixes

| Symptom | Fix |
|---|---|
| Nothing happens when I send a WhatsApp message. | In the terminal, look for `WhatsApp client ready.`. If you don't see it, the bot isn't linked yet — go through *Linked Devices* on your phone and rescan the QR. |
| QR code expired. | Stop the bot with `Ctrl+C`, run `python bot.py` again. A fresh QR will appear. |
| Terminal says *session disconnected*. | The bot retries up to 3 times automatically. If it gives up, stop with `Ctrl+C` and run `python bot.py` again. If your phone is offline, reconnect it to the internet. |
| Bot replies "Service hiccup. Try again in a minute." | Usually means the Gemini API key is wrong or the free quota is exhausted. Double-check the key in `.env` is the full string with no leading/trailing spaces. The free tier resets each day. |
| Prices look stale or wrong. | The bot caches *product URLs* (not prices) for 7 days. Prices are always fetched live. If a product page looks wrong, the platform may have redesigned its layout — see "If selectors break" below. |
| Playwright crashes on first run, e.g. *"executable doesn't exist"*. | Run `playwright install chromium` once. On Linux you may also need `playwright install-deps`. |
| `node` not found. | Install Node.js LTS from https://nodejs.org and restart your terminal. |
| `npm install` errors with permission issues. | Run from inside the `grocery-bot/whatsapp_bridge` folder. Don't use `sudo`. |

**If platform selectors break (prices return as zero, or items show "Couldn't fetch"):** quick-commerce sites change their layouts every few months. Open `adapters/zepto.py`, `adapters/blinkit.py`, or `adapters/instamart.py` and update the `LOCATION_SELECTORS` and `PRODUCT_SELECTORS` constants at the top of each file. They are kept as class constants for exactly this reason — you never need to touch any logic.

## 7. How to stop the bot

Press `Ctrl+C` in the terminal window. Your WhatsApp link stays active so the next `python bot.py` starts faster (no QR scan needed unless WhatsApp's session expires).

## 8. How to change the address

Send `/address <your full address>` over WhatsApp at any time. The address must include a 6-digit pincode. The saved address persists across restarts. To see the current address, send `/address` with no text after it.

## 9. What this bot does NOT do

- It does not apply coupons, discount codes, payment-method offers, or membership pricing. Only the platform's listed price is compared.
- It does not place orders. You click the product links yourself.
- It does not handle more than 5 items per request. Send a longer list in two messages.
- It only compares Zepto, Blinkit, and Swiggy Instamart. No other platforms in this version.
- It is for one person — your own WhatsApp account. It does not handle multiple users.

## 10. Where things are saved

Everything the bot remembers lives in two files inside the `grocery-bot` folder:

- `bot.db` — a tiny SQLite database containing (a) your saved delivery address and pincode, (b) a 7-day cache of product URLs to avoid redoing the same search, and (c) a 90-day rolling log of your queries.
- `bot.log` — a rotating log of what the bot did (for debugging).
- `whatsapp_bridge/.wwebjs_auth/` — your WhatsApp Web session, so you don't have to rescan the QR every time.

**To wipe everything and start fresh:** stop the bot, delete `bot.db`, delete the `whatsapp_bridge/.wwebjs_auth` folder, then run `python bot.py` again and re-scan the QR.
