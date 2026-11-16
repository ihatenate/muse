# Muse: Canvas notifications

`canvas_notify.py` checks your Canvas account and sends new updates to Discord and/or Telegram:

- Overall course grade changes
- Newly graded assignments
- New assignments posted
- New class announcements

It is a plain script, not a chat bot. It runs, checks Canvas, sends anything new, and exits.

## Setup

1. Copy `.env.example` to `.env` and fill in the values. You can skip Discord or Telegram if you only want one.
2. Test it once:
   ```
   set -a; source .env; set +a
   python3 canvas_notify.py
   ```
   The first run only records what's already on Canvas, so you won't get a flood of old items. Later runs send new items.
3. Schedule it. For example, every 15 minutes with cron (`crontab -e`):
   ```
   */15 * * * * cd /path/to/muse && set -a && . ./.env && set +a && python3 canvas_notify.py >> notify.log 2>&1
   ```

## Notes

- `state.json` remembers what has already been sent. Delete it to reset (the next run will be a silent first run again).
- Keep `.env` and `state.json` private. They're listed in `.gitignore`.
- Canvas schools differ. If a course doesn't show grades, check that the course publishes its grades to students.
