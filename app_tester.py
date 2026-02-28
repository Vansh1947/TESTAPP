from __future__ import annotations

import argparse
import json
import re
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from app_utils import normalize_candidates, normalize_url
from playwright.sync_api import BrowserContext, Page, sync_playwright

USERNAME_SELECTORS = [
    "input[name='username']",
    "input[name='email']",
    "input[type='email']",
    "input[id*='user' i]",
    "input[id*='email' i]",
    "input[autocomplete='username']",
    "input[type='text']",
]

PASSWORD_SELECTORS = [
    "input[name='password']",
    "input[type='password']",
    "input[id*='pass' i]",
    "input[autocomplete='current-password']",
]

SUBMIT_SELECTORS = [
    "button[type='submit']",
    "input[type='submit']",
    "button:has-text('Sign in')",
    "button:has-text('Login')",
    "button:has-text('Log in')",
]


@dataclass
class LocatorInventory:
    links: int = 0
    buttons: int = 0
    inputs: int = 0
    forms: int = 0
    clickables: int = 0
    route_candidates: int = 0
    sample_selectors: list[str] = field(default_factory=list)


@dataclass
class PageResult:
    url: str
    depth: int
    status: str
    response_ok: bool
    page_errors: list[str] = field(default_factory=list)
    failed_requests: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    locator_inventory: LocatorInventory = field(default_factory=LocatorInventory)


@dataclass
class TestReport:
    base_url: str
    login_url: str
    started_at: str
    ended_at: str
    discovered_pages: int
    tested_pages: int
    passed_pages: int
    failed_pages: int
    total_locator_counts: dict[str, int]
    results: list[PageResult]


def pick_first_visible(page: Page, selectors: list[str]) -> str | None:
    for selector in selectors:
        loc = page.locator(selector).first
        if loc.count() > 0 and loc.is_visible():
            return selector
    return None


def perform_login(page: Page, login_url: str, username: str, password: str) -> None:
    page.goto(login_url, wait_until="domcontentloaded")
    page.wait_for_timeout(500)

    user_selector = pick_first_visible(page, USERNAME_SELECTORS)
    pass_selector = pick_first_visible(page, PASSWORD_SELECTORS)

    if not user_selector or not pass_selector:
        raise RuntimeError("Could not detect login input fields automatically")

    page.fill(user_selector, username)
    page.fill(pass_selector, password)

    submit_selector = pick_first_visible(page, SUBMIT_SELECTORS)
    if submit_selector:
        page.click(submit_selector)
    else:
        page.press(pass_selector, "Enter")

    page.wait_for_load_state("networkidle")


def collect_links(page: Page, base_url: str) -> list[str]:
    candidates = page.evaluate(
        """
        () => {
          const found = new Set();

          const addIf = (v) => {
            if (typeof v === 'string' && v.trim()) found.add(v.trim());
          };

          document.querySelectorAll('a[href], area[href]').forEach((el) => addIf(el.getAttribute('href')));
          document.querySelectorAll('[data-href]').forEach((el) => addIf(el.getAttribute('data-href')));
          document.querySelectorAll('[routerLink]').forEach((el) => addIf(el.getAttribute('routerLink')));
          document.querySelectorAll('[ng-reflect-router-link]').forEach((el) => addIf(el.getAttribute('ng-reflect-router-link')));
          document.querySelectorAll('form[action], button[formaction], input[formaction]').forEach((el) => {
            addIf(el.getAttribute('action'));
            addIf(el.getAttribute('formaction'));
          });

          document.querySelectorAll('[onclick]').forEach((el) => {
            const v = el.getAttribute('onclick') || '';
            const matches = v.match(/(?:location(?:\\.href)?|window\\.open)\\s*=?\\s*['\"]([^'\"]+)['\"]/gi) || [];
            matches.forEach((m) => {
              const inner = m.match(/['\"]([^'\"]+)['\"]/);
              if (inner && inner[1]) addIf(inner[1]);
            });
          });

          return Array.from(found);
        }
        """
    )
    return normalize_candidates(base_url, candidates)


def collect_locator_inventory(page: Page, base_url: str) -> LocatorInventory:
    payload = page.evaluate(
        """
        () => {
          const bySelector = (q) => document.querySelectorAll(q).length;

          const routeCandidates = new Set();
          const addRoute = (v) => {
            if (typeof v === 'string' && v.trim()) routeCandidates.add(v.trim());
          };

          document.querySelectorAll('a[href], area[href]').forEach((el) => addRoute(el.getAttribute('href')));
          document.querySelectorAll('[data-href]').forEach((el) => addRoute(el.getAttribute('data-href')));
          document.querySelectorAll('[routerLink],[ng-reflect-router-link]').forEach((el) => {
            addRoute(el.getAttribute('routerLink'));
            addRoute(el.getAttribute('ng-reflect-router-link'));
          });

          const sampleSelectors = [];
          const pushSample = (selector) => {
            if (sampleSelectors.length < 25) sampleSelectors.push(selector);
          };

          document.querySelectorAll('a[href], button, input, select, textarea, [role="button"], [onclick]').forEach((el) => {
            if (sampleSelectors.length >= 25) return;
            const tag = (el.tagName || '').toLowerCase();
            const id = el.id ? `#${el.id}` : '';
            const name = el.getAttribute('name');
            const cls = (el.className || '').toString().trim().split(/\s+/).filter(Boolean).slice(0, 2).join('.');
            const attr = name ? `[name="${name}"]` : '';
            const classPart = cls ? `.${cls}` : '';
            pushSample(`${tag}${id}${attr}${classPart}`);
          });

          return {
            links: bySelector('a[href], area[href]'),
            buttons: bySelector('button, [role="button"]'),
            inputs: bySelector('input, select, textarea'),
            forms: bySelector('form'),
            clickables: bySelector('a[href], button, [role="button"], [onclick], [data-href]'),
            route_candidates: routeCandidates.size,
            sample_selectors: sampleSelectors,
          };
        }
        """
    )

    return LocatorInventory(
        links=int(payload.get("links", 0)),
        buttons=int(payload.get("buttons", 0)),
        inputs=int(payload.get("inputs", 0)),
        forms=int(payload.get("forms", 0)),
        clickables=int(payload.get("clickables", 0)),
        route_candidates=int(payload.get("route_candidates", 0)),
        sample_selectors=list(payload.get("sample_selectors", [])),
    )


def test_page(context: BrowserContext, base_url: str, url: str, depth: int) -> PageResult:
    page = context.new_page()
    page_errors: list[str] = []
    failed_requests: list[str] = []

    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on(
        "requestfailed",
        lambda req: failed_requests.append(f"{req.method} {req.url} => {req.failure}"),
    )

    response = page.goto(url, wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle")

    response_ok = bool(response and response.ok)
    status = "passed" if response_ok and not page_errors and not failed_requests else "failed"

    notes: list[str] = []
    title = page.title().strip()
    if title:
        notes.append(f"title={title}")

    locator_inventory = collect_locator_inventory(page, base_url)

    result = PageResult(
        url=url,
        depth=depth,
        status=status,
        response_ok=response_ok,
        page_errors=page_errors,
        failed_requests=failed_requests,
        notes=notes,
        locator_inventory=locator_inventory,
    )

    page.close()
    return result


def crawl_and_test(
    base_url: str,
    login_url: str,
    username: str,
    password: str,
    max_pages: int,
    max_depth: int,
    headful: bool,
    extra_paths: list[str],
) -> TestReport:
    started = datetime.now(timezone.utc)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not headful)
        context = browser.new_context(ignore_https_errors=True)
        page = context.new_page()

        perform_login(page, login_url, username, password)

        start_page = normalize_url(base_url, page.url) or base_url

        queue: deque[tuple[str, int]] = deque([(start_page, 0)])
        seen: set[str] = {start_page}

        for path in extra_paths:
            forced_url = normalize_url(base_url, path)
            if forced_url and forced_url not in seen:
                seen.add(forced_url)
                queue.append((forced_url, 0))

        results: list[PageResult] = []

        while queue and len(results) < max_pages:
            current_url, depth = queue.popleft()
            result = test_page(context, base_url, current_url, depth)
            results.append(result)

            if depth >= max_depth:
                continue

            explore_page = context.new_page()
            explore_page.goto(current_url, wait_until="domcontentloaded")
            explore_page.wait_for_load_state("networkidle")

            for next_url in collect_links(explore_page, base_url):
                if next_url in seen:
                    continue
                if re.search(r"/(logout|signout|sign-out)$", next_url, re.IGNORECASE):
                    continue
                seen.add(next_url)
                queue.append((next_url, depth + 1))

            explore_page.close()

        browser.close()

    ended = datetime.now(timezone.utc)
    passed = sum(1 for r in results if r.status == "passed")
    failed = len(results) - passed

    total_locator_counts = {
        "links": sum(r.locator_inventory.links for r in results),
        "buttons": sum(r.locator_inventory.buttons for r in results),
        "inputs": sum(r.locator_inventory.inputs for r in results),
        "forms": sum(r.locator_inventory.forms for r in results),
        "clickables": sum(r.locator_inventory.clickables for r in results),
        "route_candidates": sum(r.locator_inventory.route_candidates for r in results),
    }

    return TestReport(
        base_url=base_url,
        login_url=login_url,
        started_at=started.isoformat(),
        ended_at=ended.isoformat(),
        discovered_pages=len(seen),
        tested_pages=len(results),
        passed_pages=passed,
        failed_pages=failed,
        total_locator_counts=total_locator_counts,
        results=results,
    )


def write_json_report(path: Path, report: TestReport) -> None:
    payload = asdict(report)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def write_markdown_report(path: Path, report: TestReport) -> None:
    lines = [
        "# App Test Report",
        "",
        f"- Base URL: `{report.base_url}`",
        f"- Login URL: `{report.login_url}`",
        f"- Started: `{report.started_at}`",
        f"- Ended: `{report.ended_at}`",
        f"- Discovered pages: **{report.discovered_pages}**",
        f"- Tested pages: **{report.tested_pages}**",
        f"- Passed: **{report.passed_pages}**",
        f"- Failed: **{report.failed_pages}**",
        "",
        "## Locator Coverage (aggregate)",
        "",
        f"- Links: **{report.total_locator_counts['links']}**",
        f"- Buttons: **{report.total_locator_counts['buttons']}**",
        f"- Inputs: **{report.total_locator_counts['inputs']}**",
        f"- Forms: **{report.total_locator_counts['forms']}**",
        f"- Clickables: **{report.total_locator_counts['clickables']}**",
        f"- Route candidates: **{report.total_locator_counts['route_candidates']}**",
        "",
        "## Results",
        "",
        "| Status | Depth | URL | Notes | Locator Summary |",
        "|---|---:|---|---|---|",
    ]

    for r in report.results:
        note = "; ".join(r.notes)
        inv = r.locator_inventory
        inv_summary = (
            f"links={inv.links}, buttons={inv.buttons}, inputs={inv.inputs}, "
            f"forms={inv.forms}, clickables={inv.clickables}, routes={inv.route_candidates}"
        )
        lines.append(f"| {r.status} | {r.depth} | `{r.url}` | {note} | {inv_summary} |")

    lines.append("")
    lines.append("## Failures")
    lines.append("")

    for r in report.results:
        if r.status != "failed":
            continue
        lines.append(f"### `{r.url}`")
        if not r.response_ok:
            lines.append("- Response was not OK")
        if r.page_errors:
            lines.append("- Page errors:")
            lines.extend([f"  - `{e}`" for e in r.page_errors])
        if r.failed_requests:
            lines.append("- Failed requests:")
            lines.extend([f"  - `{e}`" for e in r.failed_requests])
        if r.locator_inventory.sample_selectors:
            lines.append("- Sample selectors from inspect-like DOM scan:")
            lines.extend([f"  - `{sel}`" for sel in r.locator_inventory.sample_selectors[:15]])
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Authenticated full-app smoke tester")
    parser.add_argument("--base-url", required=True, help="Base app URL")
    parser.add_argument("--login-url", help="Login URL (defaults to base-url)")
    parser.add_argument("--username", required=True, help="Login username/email")
    parser.add_argument("--password", required=True, help="Login password")
    parser.add_argument("--max-pages", type=int, default=150, help="Maximum pages to test")
    parser.add_argument("--max-depth", type=int, default=3, help="Maximum crawl depth")
    parser.add_argument("--headful", action="store_true", help="Run browser in headed mode")
    parser.add_argument("--report-json", default="report.json", help="Path for JSON report")
    parser.add_argument("--report-md", default="report.md", help="Path for markdown report")
    parser.add_argument(
        "--extra-path",
        action="append",
        default=[],
        help="Additional module path/URL to force-test (repeatable)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    login_url = args.login_url or args.base_url

    report = crawl_and_test(
        base_url=args.base_url,
        login_url=login_url,
        username=args.username,
        password=args.password,
        max_pages=args.max_pages,
        max_depth=args.max_depth,
        headful=args.headful,
        extra_paths=args.extra_path,
    )

    json_path = Path(args.report_json)
    md_path = Path(args.report_md)
    write_json_report(json_path, report)
    write_markdown_report(md_path, report)

    print(f"Test complete. Passed={report.passed_pages} Failed={report.failed_pages}")
    print(
        "Locator totals: "
        f"links={report.total_locator_counts['links']} "
        f"buttons={report.total_locator_counts['buttons']} "
        f"inputs={report.total_locator_counts['inputs']} "
        f"forms={report.total_locator_counts['forms']} "
        f"clickables={report.total_locator_counts['clickables']}"
    )
    print(f"JSON report: {json_path}")
    print(f"Markdown report: {md_path}")


if __name__ == "__main__":
    main()
