# PROTOTYPE-GIFT-NOTICE

Track 1's minimum demo: turn a gift notice into a gift record a volunteer can check, and one thank-you draft a person approves.

## What it does

- **Paste a notice.** A regex parser (no model, no API key) pulls date, donor, amount, stated purpose and reference into an editable row, with the original notice shown beside it. Fields it could not find are named so the volunteer fills them in from the notice.
- **Approve.** The row and its editable thank-you draft are saved to `data/gifts.json`. The draft is in QWELL's voice, keeps the donor's stated purpose word for word, says it is from QWELL and says how to opt out. Drafts stay editable after approval. **Export CSV** downloads every approved gift with its draft. **Reset all** empties the file.
- **Duplicates.** A notice with the same reference, or the same date, donor and amount, as an approved gift is flagged on paste and again on approve. It is not added; it goes to "Flagged for review" for a person to decide. The total and the drafts do not change.
- **Mock API inbox.** "Load gift notices" reads `GET /test-inbox` from a local mock API (only `127.0.0.1` or `localhost` is allowed) and lists the platform's gift notices, such as Alex's `DEMO-AX-1103` and `DEMO-AX-1201`. Click one to paste it.
- **Platform export check (read-only).** "Check the pack's ActBlue export" reads `data/fundraising/track2/platform-exports/actblue_charities_export.csv` and lists repeated gifts. It catches Alex's December 1 gift (`DEMO-AX-1201`), listed twice with the same `receipt_id`. It saves nothing.
- **Optional Claude.** If `ANTHROPIC_API_KEY` is set and `anthropic` is installed, a "Polish with Claude" button rewrites the draft with `claude-haiku-5-5`, sending only the draft, amount and purpose. The result is rejected in favor of the template if it drops the purpose, QWELL's name or the opt-out line, or adds a number. Tokens and cost are printed in the terminal and shown on the page. Without a key the button is hidden and the template is used.

Who decides what: the parser proposes fields; a person checks them, approves the record, edits the thank-you and decides on every flagged duplicate. Nothing is sent from this page.

## Run

Python 3.9 or newer, standard library only. From the repo root:

```
python prototypes/gift-notice/app.py          # http://127.0.0.1:8801
python prototypes/gift-notice/test_gift_notice.py
```

`--port` and `--data <file.json>` change the port and the data file.

## Demo steps

1. Open http://127.0.0.1:8801, click **Use the test notice**, then **Read the notice**. The row shows 2026-12-10, Juniper Circle, 250.00, volunteer training, DEMO-017.
2. Edit the thank-you if you like, then **Approve and save**. The total reads \$250.00 and one draft appears.
3. Paste the same notice again and click **Read the notice**: it is flagged as a possible duplicate of G-0001. **Approve and save** refuses to add it and lists it under "Flagged for review". The total stays \$250.00 with one draft.
4. **Export CSV**: one row, amount 250.00, with the thank-you.
5. Optional, pack data: start a mock with `python mock-api/server.py --port 8901`, move its clock with `curl -s -X POST http://127.0.0.1:8901/clock/advance -d '{"to":"2026-12-02T09:00:00-06:00"}'`, set the mock address to `http://127.0.0.1:8901` and click **Load gift notices**. Approve `AX-09`, then click **Check the pack's ActBlue export**: both export lines for `DEMO-AX-1201` show as already approved.

## Cost per run

The default path makes no model call and costs \$0. With "Polish with Claude", one call to `claude-haiku-5-5` (\$0.10 per million input tokens, \$0.50 per million output tokens) sends a draft of about 100 words. The page prints the real token counts and cost for each call; no measured run exists yet, because this machine has no API key.

## Not built

- Thank-you drafts don't check contact preferences or the do-not-contact list, and nothing is recorded in the mock outbox. A person still decides whether to send.
- The platform export check flags repeats but doesn't import rows as gifts.
