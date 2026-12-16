"""Choose a form date through the active desktop or mobile control."""
from datetime import date


def choose_date(page, value):
    native = page.locator("#personal input[name=date]")
    if native.is_visible():
        native.fill(value)
        return
    page.locator(".calendar-trigger").click()
    dialog = page.get_by_role("dialog", name="대회일 선택")
    year, month, _ = map(int, dialog.locator("[tabindex='0']").get_attribute("aria-label").split("-"))
    target = date.fromisoformat(value)
    for _ in range(abs(target.year-year)):
        dialog.get_by_text("다음 해" if target.year > year else "이전 해", exact=True).click()
    for _ in range(abs(target.month-month)):
        dialog.get_by_text("다음 달" if target.month > month else "이전 달", exact=True).click()
    dialog.get_by_role("button", name=value, exact=True).click()


def fill_record_field(page, key, value):
    if key == "date":
        choose_date(page, value)
    else:
        page.locator(f'#personal [name="{key}"]').fill(value)
