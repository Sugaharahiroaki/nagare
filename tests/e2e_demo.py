"""商談用デモシナリオ（1〜7）をブラウザで通しで確認するスクリプト。

使い方（別の画面で runserver を起動しておく）:
    pip install -r requirements-dev.txt
    python tests/e2e_demo.py http://127.0.0.1:8000 <スクリーンショットの保存先フォルダ>

データを登録するため、実行後は `python manage.py reset_demo --yes --seed` で作り直してください。
Microsoft Edge を使います（Playwright 用ブラウザのダウンロードは不要）。
"""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "test-results")
OUT.mkdir(parents=True, exist_ok=True)
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
USER = os.environ.get("DEMO_USER_NAME", "kuraya")
PASSWORD = os.environ["DEMO_USER_PASSWORD"]

VIEWPORTS = {"pc": (1366, 900), "ipad-yoko": (1024, 768), "ipad-tate": (768, 1024), "phone": (390, 844)}
PAGES = ["/", "/customers/", "/customers/create/", "/orders/", "/orders/create/", "/billing/", "/sales/",
         "/analytics/", "/automation/", "/automation/logs/", "/automation/tasks/", "/products/", "/settings/",
         "/history/"]
problems = []


def watch(page, label):
    page.on("console", lambda m: problems.append(f"[{label}] console {m.type}: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: problems.append(f"[{label}] pageerror: {e}"))
    page.on("response", lambda r: problems.append(f"[{label}] HTTP {r.status}: {r.url}")
            if r.status >= 400 and "fonts.g" not in r.url else None)


def login(page):
    page.goto(BASE + "/login/")
    page.fill("#id_username", USER)
    page.fill("#id_password", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_url(BASE + "/")


def check_overflow(page, label):
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    if wide > 1:
        problems.append(f"[{label}] 横スクロールが発生しています（{wide}px）")
    missing = page.evaluate("document.querySelectorAll('i[data-lucide]').length")
    if missing:
        problems.append(f"[{label}] 表示できないアイコンが {missing} 個あります")


def scenario(browser):
    context = browser.new_context(viewport={"width": 1366, "height": 900}, locale="ja-JP")
    page = context.new_page()
    watch(page, "scenario")

    # 未ログインではログイン画面に移動する
    page.goto(BASE + "/customers/")
    assert "/login/" in page.url, page.url
    page.screenshot(path=OUT / "00-login.png")
    login(page)

    # シナリオ1：ホーム画面
    expect(page.locator("h1")).to_contain_text("植田様")
    expect(page.locator("#tasks-title")).to_contain_text("確認が必要な業務")
    tasks_before = page.locator(".task-list .task-item").count()
    page.wait_for_timeout(700)
    page.screenshot(path=OUT / "01-home.png", full_page=True)

    # シナリオ2：新規顧客登録
    page.click("a.quick-btn:has-text('新しいお客様を登録')")
    page.fill("#id_org_name", "デモ商談食堂")
    page.fill("#id_org_name_kana", "デモショウダンショクドウ")
    page.fill("#id_store_name", "本店")
    page.fill("#id_contact_name", "試験 太郎")
    page.fill("#id_phone", "000-9999-0001")
    page.fill("#id_postal_code", "000-9901")
    page.select_option("#id_prefecture", "東京都")
    page.fill("#id_city", "みどり野市")
    page.fill("#id_address", "中央9-9-9")
    page.select_option("#id_status", "active")
    page.locator("details:has(#id_closing_day) > summary").click()
    page.select_option("#id_closing_day", "31")
    page.select_option("#id_payment_due", "next_month_end")
    page.select_option("#id_payment_method", "bank")
    page.screenshot(path=OUT / "02-customer-form.png", full_page=True)
    page.click("button:has-text('この内容で登録する')")
    expect(page.locator("h1")).to_contain_text("お客様の登録が完了しました")
    expect(page.locator(".result-list li")).to_have_count(7)
    page.wait_for_timeout(2200)
    page.screenshot(path=OUT / "03-registered.png", full_page=True)

    # シナリオ3：一覧と詳細
    page.goto(BASE + "/customers/?q=デモ商談")
    expect(page.locator("table tbody tr")).to_have_count(1)
    page.click("table tbody tr")
    expect(page.locator("h1")).to_contain_text("デモ商談食堂")
    page.screenshot(path=OUT / "04-customer-detail.png", full_page=True)
    page.click("button[data-bs-target='#tab-automation']")
    expect(page.locator("#tab-automation")).to_contain_text("注文受付")
    page.click("button[data-bs-target='#tab-basic']")

    # シナリオ4：注文登録（配送先・取引条件・価格が自動で入る）
    page.click("a.btn:has-text('注文を登録')")
    expect(page.locator("#id_delivery_address")).to_have_value("東京都みどり野市中央9-9-9")
    expect(page.locator("[data-term=closing]")).to_have_text("月末締め")
    row = page.locator(".line-row").first
    row.locator("select").select_option(label=[o for o in row.locator("option").all_inner_texts() if "フィルター レギュラー" in o][0])
    expect(row.locator("[name=unit_price]")).to_have_value("12800")
    row.locator("[name=quantity]").fill("2")
    expect(page.locator("#t-total")).to_have_text("28,160円")
    page.screenshot(path=OUT / "05-order-form.png", full_page=True)
    page.click("button:has-text('この内容で注文を登録する')")
    expect(page.locator("h1")).to_contain_text("注文 ORD-")

    # シナリオ5・6：自動処理と結果
    page.screenshot(path=OUT / "06-order-before.png", full_page=True)
    page.click("button:has-text('自動処理を実行する')")
    expect(page.locator(".run-block")).to_have_count(3)
    expect(page.locator(".stepper li.done")).to_have_count(3)
    page.wait_for_timeout(2600)
    page.screenshot(path=OUT / "07-order-processed.png", full_page=True)
    page.click("button:has-text('発送済みにする')")
    page.click("button:has-text('配送完了にする')")
    expect(page.locator(".stepper li.done")).to_have_count(5)

    # シナリオ7：配送先のない注文 → 確認待ち → ホームに表示
    page.goto(BASE + "/orders/create/")
    page.fill("[data-picker-search]", "デモ商談")
    page.click(".picker-list button")
    row = page.locator(".line-row").first
    row.locator("select").select_option(index=3)
    page.fill("#id_delivery_address", "")
    expect(page.locator("#address-warning")).to_be_visible()
    page.click("button:has-text('この内容で注文を登録する')")
    page.click("button:has-text('自動処理を実行する')")
    expect(page.locator("#problem-title")).to_contain_text("確認が必要です")
    page.wait_for_timeout(900)
    page.screenshot(path=OUT / "08-order-pending.png", full_page=True)
    pending_url = page.url
    page.goto(BASE + "/")
    expect(page.locator(".task-list .task-item")).to_have_count(min(tasks_before + 1, 6))
    expect(page.locator(".task-list")).to_contain_text("デモ商談食堂")
    page.screenshot(path=OUT / "09-home-after.png", full_page=True)

    # 確認事項の解消：配送先を入力すると自動処理が再開する
    page.goto(pending_url)
    page.fill("#fix-address", "東京都みどり野市中央9-9-9")
    page.click("button:has-text('配送先を保存して、自動処理を再開する')")
    expect(page.locator(".stepper li.done")).to_have_count(3)

    # 既存法人への店舗追加
    page.goto(BASE + "/customers/create/")
    page.click("label[for=mode-existing]")
    page.fill("#org-options-search", "デモ商談")
    page.click("#org-picker .picker-list button")
    page.fill("#id_store_name", "2号店")
    page.click("button:has-text('この内容で登録する')")
    expect(page.locator("h1")).to_contain_text("お客様の登録が完了しました")
    expect(page.locator(".done-hero")).to_contain_text("デモ商談食堂")

    # 請求：プレビューと疑似発行・入金
    page.goto(BASE + "/billing/?status=issued")
    page.click("table tbody tr")
    page.fill("#id_amount", "1000")
    page.click("button:has-text('入金を登録する')")
    expect(page.locator(".page-lead .status")).to_contain_text("一部入金")
    page.screenshot(path=OUT / "10-invoice.png", full_page=True)
    context.close()


def responsive(browser):
    for name, (width, height) in VIEWPORTS.items():
        context = browser.new_context(viewport={"width": width, "height": height}, locale="ja-JP",
                                      device_scale_factor=1, has_touch=name != "pc")
        page = context.new_page()
        watch(page, name)
        login(page)
        targets = list(PAGES)
        page.goto(BASE + "/customers/")
        first_customer = page.locator("a.m-card, table tbody tr a").first.get_attribute("href")
        page.goto(BASE + "/orders/?status=delivered")
        first_order = page.locator("a.m-card, table tbody tr a").first.get_attribute("href")
        targets += [first_customer, first_customer + "edit/", first_order]
        for index, path in enumerate(targets):
            page.goto(BASE + path)
            page.wait_for_timeout(350)
            check_overflow(page, f"{name} {path}")
            slug = path.strip("/").replace("/", "-") or "home"
            if name == "pc" or index in (0, 1, 2, 3, 4, 7, 14, 16):
                page.screenshot(path=OUT / f"{name}-{slug}.png", full_page=True)
        page.goto(BASE + "/")
        if page.locator("button[data-bs-target='#sidebar']").is_visible():
            page.click("button[data-bs-target='#sidebar']")
            page.wait_for_timeout(500)
            expect(page.locator("#sidebar .side-nav a").first).to_be_visible()
            page.screenshot(path=OUT / f"{name}-menu.png")
        context.close()


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(channel="msedge", headless=True)
    scenario(browser)
    responsive(browser)
    browser.close()

print(f"スクリーンショット: {OUT.resolve()}")
if problems:
    print("問題が見つかりました:")
    for problem in dict.fromkeys(problems):
        print("  -", problem)
    sys.exit(1)
print("デモシナリオと表示確認が、すべて問題なく完了しました。")
