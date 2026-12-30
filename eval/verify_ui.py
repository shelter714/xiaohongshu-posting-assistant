#!/usr/bin/env python3
"""Prototype UI flow verification for 小红书素人发帖助手 v0.1 via Playwright."""
import json
import pathlib
from datetime import datetime, timezone
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
URL = (ROOT / '小红书素人发帖助手.html').resolve().as_uri()
OUT = ROOT / 'eval' / 'report_ui_verification.json'


def main():
    checks = []

    def check(name, cond, detail=''):
        checks.append({'name': name, 'pass': bool(cond), 'detail': str(detail)})

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/local/bin/chromium', headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1000})
        page = context.new_page()
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(URL)
        page.wait_for_timeout(400)

        check('页面标题为 v0.1 原型', 'v0.1' in page.title(), page.title())
        check('初始展示空状态', page.locator('#emptyView').is_visible() and not page.locator('#topicsView').is_visible())
        check('初始进度停在“填账号”', 'active' in (page.locator('#prog1').get_attribute('class') or ''))

        # 示例填入并生成 10 个选题
        page.click('[data-preset="career"]')
        page.wait_for_timeout(300)
        topic_count = page.locator('.topic-card').count()
        check('示例账号生成 10 个选题', topic_count == 10, f'count={topic_count}')
        check('结果标题显示赛道名称', '求职 / 面试' in page.locator('#topicsHeading').inner_text(), page.locator('#topicsHeading').inner_text())
        check('人设标签从“大三”识别为“在校生”', '在校生' in page.locator('#topicsMeta').inner_text(), page.locator('#topicsMeta').inner_text())
        check('选题带搜索/收藏/评论三类', page.locator('.topic-type.type-search').count() >= 1 and page.locator('.topic-type.type-save').count() >= 1 and page.locator('.topic-type.type-comment').count() >= 1)
        check('近期表现较好的笔记进入洞察条', '学生会面试自我介绍模板' in page.locator('#insightBar').inner_text())

        # 类型筛选
        page.click('[data-filter="save"]')
        page.wait_for_timeout(150)
        check('收藏型筛选显示 3 条', page.locator('.topic-card').count() == 3, f'count={page.locator(".topic-card").count()}')
        page.click('[data-filter="all"]')
        page.wait_for_timeout(150)

        # 选择选题 → 创作包
        page.click('[data-use-topic="t1"]')
        page.wait_for_timeout(300)
        check('进入创作包视图', page.locator('#editorView').is_visible() and not page.locator('#topicsView').is_visible())
        check('3 个标题选项', page.locator('.title-option').count() == 3)
        check('3 个封面大字选项', page.locator('.cover-option').count() == 3)
        draft_val = page.locator('#draftArea').input_value()
        check('正文初稿包含自动生成内容', len(draft_val) > 80 and '【具体怎么做】' in draft_val and '#面试穿搭' in draft_val, f'len={len(draft_val)}')
        check('初稿不含未替换占位符', '{tag}' not in draft_val and 'undefined' not in draft_val and 'NaN' not in draft_val)

        # 切换标题与封面
        first_preview = page.locator('#previewTitle').inner_text()
        second_title = page.locator('.title-option[data-title-idx="1"] .t-text').inner_text()
        page.click('.title-option[data-title-idx="1"]')
        page.wait_for_timeout(150)
        check('切换标题后预览同步且与所选一致', page.locator('#previewTitle').inner_text() == second_title and second_title != first_preview, second_title)
        page.click('.cover-option[data-cover-idx="2"]')
        page.wait_for_timeout(150)
        check('切换封面后预览同步', page.locator('#previewCoverText').inner_text().strip().replace('\n', '') == '先收藏再慢慢看', page.locator('#previewCoverText').inner_text())

        # 手动修改正文
        page.locator('#draftArea').click()
        page.locator('#draftArea').press('End')
        page.locator('#draftArea').type('\n\n这段是我自己补的真实经历。')
        page.wait_for_timeout(150)
        check('手动编辑后预览同步', '这段是我自己补的真实经历。' in page.locator('#previewBody').inner_text())
        check('手动编辑后状态提示更新', page.locator('#saveStatus').inner_text() == '已手动修改', page.locator('#saveStatus').inner_text())

        # 编辑区自检：正常初稿无风险项
        check('正常初稿未触发风险词', '未发现明显风险词' in page.locator('#riskLevel').inner_text(), page.locator('#riskLevel').inner_text())

        # 发布前自检弹窗
        page.click('#openRiskFromEditor')
        page.wait_for_timeout(150)
        check('自检弹窗打开并带入当前初稿', page.locator('#riskModal').is_visible() and '这段是我自己补的真实经历' in page.locator('#riskInput').input_value())
        page.click('#fillRiskDemoBtn')
        page.click('#runRiskCheckBtn')
        page.wait_for_timeout(150)
        flags = page.locator('#riskModalResult .flag-pill').count()
        modal_text = page.locator('#riskModalResult').inner_text()
        check('示例文案命中多类风险词', flags >= 5 and '绝对化用语' in modal_text and '导流 / 营销' in modal_text, f'flags={flags}')
        page.locator('[data-close="riskModal"]').first.click()
        page.wait_for_timeout(100)
        check('自检弹窗可关闭', not page.locator('#riskModal').is_visible())

        # 反馈记录
        page.select_option('#feedbackReason', '标题不够吸引')
        page.click('[data-feedback="adopted"]')
        page.wait_for_timeout(150)
        check('点击采用后本地统计 +1', page.locator('#statAdopt').inner_text() == '1', page.locator('#statAdopt').inner_text())
        check('反馈状态显示所选原因', '采用这篇' in page.locator('#feedbackLast').inner_text() and '标题不够吸引' in page.locator('#feedbackLast').inner_text(), page.locator('#feedbackLast').inner_text())
        stored = page.evaluate("JSON.parse(localStorage.getItem('xhs_helper_v01') || '[]')")
        check('反馈写入 localStorage', len(stored) == 1 and stored[0]['decision'] == 'adopted' and stored[0]['reason'] == '标题不够吸引', stored)
        check('进度进入“反馈记录”', 'active' in (page.locator('#prog4').get_attribute('class') or ''))

        # 历史记录弹窗
        page.click('#openHistoryBtn')
        page.wait_for_timeout(150)
        history_text = page.locator('#historyBox').inner_text()
        check('历史弹窗显示赛道、选题与反馈', '采用这篇' in history_text and '标题不够吸引' in history_text and '求职 / 面试' in history_text and '搜索型' in history_text, history_text[:160])
        page.locator('[data-close="historyModal"]').first.click()
        page.wait_for_timeout(100)

        # 换一批标题：先回到第 1 个标题，保证换批后首标题可与原首标题对比
        page.click('.title-option[data-title-idx="0"]')
        page.wait_for_timeout(100)
        before_title = page.locator('#previewTitle').inner_text()
        page.click('#rerollBtn')
        page.wait_for_timeout(200)
        after_title = page.locator('#previewTitle').inner_text()
        check('换一批后版本提示与标题更新', '第 2 版' in page.locator('#editorSub').inner_text() and after_title != before_title, after_title)
        check('换一批后正文同步刷新', '【具体怎么做】' in page.locator('#draftArea').input_value())

        # 复制全文：点击不报错并出现提示
        page.click('#copyBtn')
        page.wait_for_timeout(200)
        toast_text = page.locator('#toast').inner_text()
        check('复制全文点击后给出提示', ('已复制' in toast_text) or ('复制失败' in toast_text), toast_text)

        # 换选题
        page.click('#changeTopicBtn')
        page.wait_for_timeout(150)
        check('换选题返回选题列表', page.locator('#topicsView').is_visible() and page.locator('.topic-card').count() == 10)

        # 清空记录
        page.click('#openHistoryBtn')
        page.click('#clearHistoryBtn')
        page.wait_for_timeout(150)
        check('清空记录后统计归零', page.locator('#statAdopt').inner_text() == '0' and page.locator('#statReject').inner_text() == '0' and page.locator('#statRevise').inner_text() == '0')
        check('清空后历史弹窗显示空状态', '还没有本地记录' in page.locator('#historyBox').inner_text())
        page.locator('[data-close="historyModal"]').first.click()

        # 移动端：390px 无横向溢出，主流程可用
        mobile = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True)
        mp = mobile.new_page()
        mp.on('pageerror', lambda e: errors.append('mobile:' + str(e)))
        mp.goto(URL)
        mp.wait_for_timeout(300)
        check('移动端首屏无横向溢出', mp.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1'), mp.evaluate('[document.documentElement.scrollWidth, window.innerWidth]'))
        mp.click('[data-preset="study"]')
        mp.wait_for_timeout(300)
        check('移动端示例可生成 10 个选题', mp.locator('.topic-card').count() == 10, f'count={mp.locator(".topic-card").count()}')
        check('移动端选题页无横向溢出', mp.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1'), mp.evaluate('[document.documentElement.scrollWidth, window.innerWidth]'))
        mp.click('[data-use-topic="t1"]')
        mp.wait_for_timeout(250)
        check('移动端可进入创作包', mp.locator('#editorView').is_visible() and mp.locator('.title-option').count() == 3)
        check('移动端创作包无横向溢出', mp.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1'), mp.evaluate('[document.documentElement.scrollWidth, window.innerWidth]'))
        mobile.close()
        browser.close()

    check('全程无 console error / pageerror', len(errors) == 0, errors)
    passed = sum(1 for c in checks if c['pass'])
    report = {
        'version': 'v0.1',
        'generatedAt': datetime.now(timezone.utc).isoformat(),
        'url': URL,
        'allPassed': passed == len(checks),
        'passed': passed,
        'total': len(checks),
        'errors': errors,
        'checks': checks
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'allPassed': report['allPassed'], 'passed': passed, 'total': len(checks), 'out': str(OUT)}, ensure_ascii=False))
    for c in checks:
        if not c['pass']:
            print('FAIL', c)


if __name__ == '__main__':
    main()