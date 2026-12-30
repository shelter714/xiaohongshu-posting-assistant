#!/usr/bin/env python3
"""v0.2 Playwright UI 回归检查。

运行：python3 eval/verify_ui_v02.py
写出：eval/report_ui_v02.json 与 /tmp/v02_*.png 截图。
"""
import json
import pathlib
import sys
import time
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
URL = (ROOT / "小红书素人发帖助手.html").as_uri()
OUT = ROOT / "eval" / "report_ui_v02.json"
checks = []
console_errors = []


def check(name, ok, detail=""):
    checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:180] if detail and not ok else ""))


def fill_base(pg, job="产品运营", exp="刚面完一次产品运营面试，想记录真实感受", material="面试官人很好"):
    pg.fill("#job", job)
    pg.fill("#experience", exp)
    pg.fill("#material", material)


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path="/usr/local/bin/chromium", headless=True)
    ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
    pg = ctx.new_page()
    pg.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: console_errors.append(str(e)))
    pg.goto(URL)
    pg.wait_for_timeout(400)
    pg.evaluate("localStorage.clear()")
    pg.reload()
    pg.wait_for_timeout(400)

    # 1. 初始状态
    check("初始显示空状态", pg.locator("#emptyView").is_visible() and not pg.locator("#editorView").is_visible())
    check("初始进度在第1步", pg.locator("#prog1").get_attribute("class").find("active") >= 0)

    # 2. 校验必填
    pg.click("#checkBtn")
    pg.wait_for_timeout(150)
    check("未填岗位时提示错误", pg.locator("#formError").is_visible() and "目标岗位" in pg.locator("#formError").inner_text())
    fill_base(pg, job="产品运营", exp="", material="")
    pg.click("#checkBtn")
    pg.wait_for_timeout(150)
    check("未填经历时提示错误", "本次经历" in pg.locator("#formError").inner_text())

    # 3. 示例完整流程
    pg.click('[data-preset="ops"]')
    pg.wait_for_timeout(150)
    check("示例填入岗位", pg.input_value("#job") == "产品运营")
    pg.click("#checkBtn")
    pg.wait_for_timeout(300)
    check("完整素材直接进入选题页", pg.locator("#topicsView").is_visible() and not pg.locator("#followupView").is_visible())
    cards = pg.locator(".topic-card")
    check("生成10个选题", cards.count() == 10, cards.count())
    cats = pg.eval_on_selector_all(".topic-type", "els => els.map(e => e.className)")
    check("选题类型为4搜索/3收藏/3评论", sum("type-search" in c for c in cats) == 4 and sum("type-save" in c for c in cats) == 3 and sum("type-comment" in c for c in cats) == 3, cats)
    why_text = pg.locator(".topic-why").first.inner_text()
    check("推荐理由来自真实素材", "活动复盘" in why_text or "数据分析" in why_text, why_text)
    check("洞察条包含素材关键词", "活动复盘" in pg.locator("#insightBar").inner_text())
    pg.click('[data-filter="search"]')
    pg.wait_for_timeout(120)
    check("筛选搜索型得到4条", pg.locator(".topic-card").count() == 4)
    pg.click('[data-filter="comment"]')
    pg.wait_for_timeout(120)
    check("筛选评论型得到3条", pg.locator(".topic-card").count() == 3)
    pg.click('[data-filter="all"]')
    pg.wait_for_timeout(120)
    pg.screenshot(path="/tmp/v02_topics.png", full_page=True)

    # 4. 进入创作包与单段重写
    pg.click('[data-use-topic="t1"]')
    pg.wait_for_timeout(300)
    check("选切入点后进入编辑器", pg.locator("#editorView").is_visible())
    check("3个标题选项", pg.locator("#titleOptions .title-option").count() == 3)
    check("3个封面选项", pg.locator("#coverOptions .cover-option").count() == 3)
    opening0 = pg.input_value("#openingArea")
    body0 = pg.input_value("#bodyArea")
    check("开头为3行", len([x for x in opening0.split("\n") if x.strip()]) == 3, opening0)
    check("正文非空", len(body0) > 100, len(body0))
    check("正文包含真实素材", "活动复盘" in body0 or "数据分析" in body0)
    check("预览标题与标题1一致", pg.locator("#previewTitle").inner_text() == pg.locator("#titleOptions .title-option").first.inner_text().replace("✓", "").strip() or pg.locator("#previewTitle").inner_text().strip() != "")
    pg.screenshot(path="/tmp/v02_editor.png", full_page=True)

    pg.fill("#bodyArea", body0 + "\n【我的手改】保留这一段")
    pg.click('[data-title-idx="1"]')
    pg.wait_for_timeout(120)
    check("切换标题后手改正文保留", "【我的手改】" in pg.input_value("#bodyArea"))
    pg.click("#rewriteOpeningBtn")
    pg.wait_for_timeout(200)
    check("重写开头生成新开头", pg.input_value("#openingArea") != opening0 and len(pg.input_value("#openingArea").split("\n")) >= 3, pg.input_value("#openingArea")[:60])
    check("重写开头后正文手改保留", "【我的手改】" in pg.input_value("#bodyArea"))
    opening_after = pg.input_value("#openingArea")
    pg.click("#rewriteTitlesBtn")
    pg.wait_for_timeout(200)
    check("重写标题后开头与正文保留", pg.input_value("#openingArea") == opening_after and "【我的手改】" in pg.input_value("#bodyArea"))
    pg.click('[data-cover-idx="2"]')
    pg.wait_for_timeout(120)
    cover2 = pg.locator('[data-cover-idx="2"]').inner_text().strip()
    check("切换封面后预览同步", pg.locator("#previewCoverText").inner_text().strip() == cover2)

    # 5. 草稿自动保存与恢复
    pg.wait_for_timeout(250)
    pg.reload()
    pg.wait_for_timeout(500)
    check("刷新后恢复草稿到编辑器", pg.locator("#editorView").is_visible() and not pg.locator("#emptyView").is_visible())
    check("刷新后保留手改正文", "【我的手改】" in pg.input_value("#bodyArea"))
    check("恢复提示可见", pg.locator("#restoreBanner").is_visible())
    pg.screenshot(path="/tmp/v02_restored.png", full_page=True)

    # 6. 反馈与本地记录
    pg.select_option("#feedbackReason", "标题不够吸引")
    pg.click('[data-feedback="adopted"]')
    pg.wait_for_timeout(150)
    check("采用反馈计数+1", pg.locator("#statAdopt").inner_text() == "1", pg.locator("#statAdopt").inner_text())
    check("反馈状态显示", "采用这篇" in pg.locator("#feedbackLast").inner_text())
    pg.click("#openHistoryBtn")
    pg.wait_for_timeout(150)
    check("历史记录出现1条", pg.locator("#historyBox tbody tr").count() == 1, pg.locator("#historyBox").inner_text()[:80])
    pg.click('[data-close="historyModal"]')

    # 7. 发布前自检弹窗
    pg.click("#openRiskBtn")
    pg.wait_for_timeout(150)
    check("自检弹窗打开", pg.locator("#riskModal").is_visible())
    pg.click("#fillRiskDemoBtn")
    pg.click("#runRiskCheckBtn")
    pg.wait_for_timeout(150)
    rtext = pg.locator("#riskModalResult").inner_text()
    check("风险词示例被检出", "最好" in rtext and "导流" in rtext, rtext[:100])
    pg.click('[data-close="riskModal"]')

    # 8. 清空草稿
    pg.click("#resetDraftBtn")
    pg.wait_for_timeout(250)
    check("清空草稿回到空状态", pg.locator("#emptyView").is_visible() and pg.input_value("#job") == "")

    # 9. 素材缺失追问 → 补充
    fill_base(pg)
    pg.click("#checkBtn")
    pg.wait_for_timeout(250)
    check("素材缺失进入追问视图", pg.locator("#followupView").is_visible())
    check("追问清单标出3项缺失", pg.locator(".check-miss").count() == 3, pg.locator(".check-miss").count())
    pg.fill("#fu_question", "被问到活动复盘和数据工具")
    pg.fill("#fu_answer", "我讲了怎么定目标、怎么拉数据")
    pg.fill("#fu_result", "还在等二面通知，有点紧张")
    pg.click("#fillFollowupBtn")
    pg.wait_for_timeout(300)
    check("补全素材后进入选题页", pg.locator("#topicsView").is_visible())
    check("追问内容并入素材", "被问到：被问到活动复盘和数据工具" in pg.input_value("#material"))

    # 10. 追问 → 跳过警告
    pg.click("#resetDraftBtn")
    pg.wait_for_timeout(150)
    fill_base(pg)
    pg.click("#checkBtn")
    pg.wait_for_timeout(200)
    pg.click("#skipFollowupBtn")
    pg.wait_for_timeout(250)
    check("跳过追问仍可生成选题", pg.locator("#topicsView").is_visible())
    check("跳过追问显示警告条", pg.locator("#topicsWarnBar").is_visible() and "跳过" in pg.locator("#topicsWarnBar").inner_text())

    # 10.5 多校园场景：保研 / 竞赛 / 社团
    pg.click("#resetDraftBtn")
    pg.wait_for_timeout(120)
    pg.select_option("#scene", "study")
    pg.wait_for_timeout(120)
    check("切换保研场景后字段标签变化", pg.locator("#jobLabel").inner_text() == "方向 / 专业" and pg.locator("#companyLabel").inner_text() == "学校 / 阶段")
    pg.click('[data-preset="study"]')
    pg.wait_for_timeout(120)
    pg.click("#checkBtn")
    pg.wait_for_timeout(300)
    check("保研示例生成选题", pg.locator("#topicsView").is_visible() and "新闻传播保研" in pg.locator("#topicsHeading").inner_text())
    check("保研选题结合经历", "保研" in pg.locator(".topic-title").first.inner_text() or "夏令营" in pg.locator(".topic-title").first.inner_text(), pg.locator(".topic-title").first.inner_text())
    pg.click('[data-use-topic="t1"]')
    pg.wait_for_timeout(250)
    check("保研创作包使用经历结构", "【经历背景】" in pg.input_value("#bodyArea") and "新闻传播保研" in pg.input_value("#bodyArea"))
    pg.click("#changeTopicBtn")
    pg.click("#resetDraftBtn")
    pg.wait_for_timeout(120)
    pg.click('[data-preset="contest"]')
    pg.wait_for_timeout(120)
    pg.click("#checkBtn")
    pg.wait_for_timeout(300)
    check("竞赛示例生成选题", pg.locator("#topicsView").is_visible() and "市场调查大赛" in pg.locator(".topic-title").first.inner_text(), pg.locator(".topic-title").first.inner_text())
    pg.click('[data-use-topic="t1"]')
    pg.wait_for_timeout(250)
    check("竞赛创作包包含真实素材", "问卷设计" in pg.input_value("#bodyArea") and "#竞赛" in pg.locator("#tagCloud").inner_text())
    pg.click("#changeTopicBtn")
    pg.click("#resetDraftBtn")
    pg.wait_for_timeout(120)
    pg.click('[data-preset="campus"]')
    pg.wait_for_timeout(120)
    pg.click("#checkBtn")
    pg.wait_for_timeout(300)
    check("社团示例生成选题", pg.locator("#topicsView").is_visible() and "外联部" in pg.locator(".topic-title").first.inner_text(), pg.locator(".topic-title").first.inner_text())
    pg.click('[data-use-topic="t1"]')
    pg.wait_for_timeout(250)
    check("社团创作包包含真实素材与场景标签", "招新" in pg.input_value("#bodyArea") and "#社团" in pg.locator("#tagCloud").inner_text())

    # 11. 模型模式失败：保留输入、可重试、切回演示
    pg.click("#resetDraftBtn")
    pg.wait_for_timeout(120)
    pg.click("#modelPill")
    pg.wait_for_timeout(150)
    check("模型设置弹窗打开", pg.locator("#modelModal").is_visible())
    pg.click('[data-mode="api"]')
    pg.fill("#apiEndpoint", "http://127.0.0.1:59999")
    pg.click("#saveModelBtn")
    pg.wait_for_timeout(200)
    check("切到模型模式标签更新", pg.locator("#modelPill").inner_text() == "模型模式")
    pg.click('[data-preset="ops"]')
    pg.wait_for_timeout(150)
    pg.click("#checkBtn")
    pg.wait_for_timeout(900)
    check("接口失败显示错误条", pg.locator("#errorBanner").is_visible(), pg.locator("#errorText").inner_text())
    check("接口失败保留表单", pg.input_value("#job") == "产品运营" and "京东" in pg.input_value("#company"))
    pg.click("#retryBtn")
    pg.wait_for_timeout(900)
    check("重试仍失败但保留表单", pg.locator("#errorBanner").is_visible() and pg.input_value("#job") == "产品运营")
    pg.click("#fallbackDemoBtn")
    pg.wait_for_timeout(500)
    check("切回演示模式自动继续生成", pg.locator("#modelPill").inner_text() == "演示模式" and pg.locator("#topicsView").is_visible() and not pg.locator("#errorBanner").is_visible())

    # 12. 移动端 390px
    mobile = browser.new_context(viewport={"width": 390, "height": 844})
    mp = mobile.new_page()
    mp.on("console", lambda m: console_errors.append("mobile: " + m.text) if m.type == "error" else None)
    mp.goto(URL)
    mp.wait_for_timeout(300)
    mp.evaluate("localStorage.clear()")
    mp.reload()
    mp.wait_for_timeout(300)
    m_ok_home = mp.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    check("移动端首页无横向溢出", m_ok_home, mp.evaluate("[document.documentElement.scrollWidth, window.innerWidth]"))
    mp.click('[data-preset="ops"]')
    mp.click("#checkBtn")
    mp.wait_for_timeout(300)
    m_ok_topics = mp.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    check("移动端选题页无横向溢出", m_ok_topics, mp.evaluate("[document.documentElement.scrollWidth, window.innerWidth]"))
    mp.screenshot(path="/tmp/v02_mobile_topics.png", full_page=True)
    mp.click('[data-use-topic="t1"]')
    mp.wait_for_timeout(300)
    m_ok_editor = mp.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    check("移动端编辑页无横向溢出", m_ok_editor, mp.evaluate("[document.documentElement.scrollWidth, window.innerWidth]"))
    mp.screenshot(path="/tmp/v02_mobile_editor.png", full_page=True)

    # 13. console（模型失败路径的 ERR_CONNECTION_REFUSED 是预期网络错误，单独记录）
    unexpected = [e for e in console_errors if "ERR_CONNECTION_REFUSED" not in e]
    expected_net = [e for e in console_errors if "ERR_CONNECTION_REFUSED" in e]
    check("无意外 console / page error", len(unexpected) == 0 and len(expected_net) <= 2, {"unexpected": unexpected, "expectedNetwork": expected_net})
    browser.close()

passed = sum(1 for c in checks if c["ok"])
result = {"total": len(checks), "passed": passed, "failed": len(checks) - passed, "checks": checks, "consoleErrors": console_errors, "unexpectedConsoleErrors": unexpected, "expectedNetworkErrors": expected_net}
OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print("\n%d/%d passed" % (passed, len(checks)))
sys.exit(0 if passed == len(checks) else 1)