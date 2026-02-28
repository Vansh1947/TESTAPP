# Full App Smoke Tester

This project provides a command-line app that accepts:

- App URL
- Login credentials

and performs an authenticated crawl-based smoke test across discoverable modules/pages in the app.

## What it does

1. Opens your app and logs in with provided credentials.
2. Discovers same-domain routes/modules by crawling internal links (`a[href]`, router-link attributes, data-href, form actions, and common `onclick` navigation patterns).
3. Visits every discovered module and runs checks:
   - page responds successfully
   - no uncaught page errors
   - no failed network requests
4. Performs an inspect-like DOM scan on each page to collect locator coverage:
   - links, buttons, inputs, forms, clickables
   - route candidate count
   - sample selector strings
5. Produces machine-readable (JSON) and human-readable (Markdown) reports.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
python app_tester.py \
  --base-url "https://your-app.example.com" \
  --username "your_user" \
  --password "your_password" \
  --extra-path "/admin" \
  --extra-path "/settings/users"
```

## CLI options

```bash
python app_tester.py --help
```

Important options:

- `--base-url`: root app URL
- `--login-url`: explicit login URL (defaults to `base-url`)
- `--username` / `--password`: credentials
- `--max-pages`: crawl limit (default: 150)
- `--max-depth`: BFS depth (default: 3)
- `--headful`: run browser in headed mode for debugging
- `--report-json`: output JSON report path
- `--report-md`: output markdown report path
- `--extra-path`: force-test specific modules/routes even if crawler cannot detect them (repeatable)

## Important note about “all locators”

No crawler can guarantee 100% of hidden/dynamic app flows automatically. This tool covers common route locators and inspects each page DOM, but for modules not linked in UI or loaded only after specific actions, provide them via `--extra-path`.

## Notes

- This is a safe smoke test and does not perform destructive operations.
- For apps with custom login flows, you can tune selectors in `app_tester.py` constants.
