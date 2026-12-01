import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from bs4 import BeautifulSoup

from scripts.collect import ROOT, build_contest, canonical_url, comap_notice, extract_dates, merge_contest, publisher_for, run


class DateEvidenceTests(unittest.TestCase):
    def test_distinguishes_signup_payment_and_start(self):
        lines = ['校内报名截止：2027年1月10日17:00；缴费截止：2027年1月11日18:00。',
                 '组委会报名截止时间：2027年1月20日。', '比赛时间：2027年2月1日 至 2027年2月4日']
        url = 'https://sz.tju.edu.cn/notice.htm'
        dates, conflicts = extract_dates(lines, url, campus=True)
        self.assertEqual(conflicts, [])
        self.assertEqual(dates, {
            'campusDeadline': {'value': '2027-01-10T17:00:00+08:00', 'url': url},
            'officialDeadline': {'value': '2027-01-20', 'url': url},
            'eventStart': {'value': '2027-02-01', 'url': url},
            'eventEnd': {'value': '2027-02-04', 'url': url},
        })

    def test_other_dates_remain_unknown(self):
        for lines, campus in [(['报名截止：1月20日'], False), (['报名截止：2027年1月20日'], True),
                              (['报名截止：2027年1月20日 04:00 EST'], False), (['比赛报名费：2027年1月20日'], False),
                              (['报名截止：2027年2月30日'], False)]:
            with self.subTest(lines=lines):
                self.assertEqual(extract_dates(lines, 'https://example.org/', campus), ({}, []))

    def test_shenzhen_date_from_dated_announcement(self):
        found, conflicts = extract_dates(['项目申报时间为即日起至9月21日，随后组织评选。'], 'https://www.sz.gov.cn/', reference=date(2026, 8, 21))
        self.assertFalse(conflicts)
        self.assertEqual(found['officialDeadline']['value'], '2026-09-21')

    def test_conflicting_dates_are_not_extracted(self):
        found, conflicts = extract_dates(['报名截止：2027年1月20日', '报名截止：2027年1月25日'], 'https://example.org/')
        self.assertNotIn('officialDeadline', found)
        self.assertEqual(conflicts, ['officialDeadline'])

    def test_comap_converts_est_to_beijing_time_with_date_rollover(self):
        lines = ['Undergraduate students', '2027 Contest Dates and Times:',
                 'Registration Deadline: Before 3:00 p.m. EST on Thursday, January 28, 2027.',
                 'Contest Starts: 5:00 p.m. EST on Thursday, January 28, 2027.',
                 'Contest Ends: 8:00 p.m. EST on Monday, February 1, 2027.']
        row = comap_notice('https://www.contest.comap.com/', lines)
        self.assertEqual(row['officialDeadline']['value'], '2027-01-29T04:00:00+08:00')
        self.assertEqual(row['eventEnd']['value'], '2027-02-02T09:00:00+08:00')


class SourceAndMergeTests(unittest.TestCase):
    def test_repeated_update_is_idempotent_and_conflict_keeps_prior_value(self):
        seed = json.loads((ROOT / 'config/seed.json').read_text(encoding='utf-8'))['contests'][0]
        data = {}
        self.assertIsNone(merge_contest(data, seed))
        self.assertIsNone(merge_contest(data, seed))
        updated = {**seed, 'officialDeadline': {**seed['officialDeadline'], 'value': '2027-02-05'}}
        self.assertIn('冲突', merge_contest(data, updated))
        self.assertEqual(data, {seed['id']: seed})

    def test_only_verified_wechat_account_can_publish(self):
        url = 'https://mp.weixin.qq.com/s/test-fixture'
        soup = BeautifulSoup('<div id="js_name">示例官方号</div><script>var biz = "YWJj==";</script>', 'html.parser')
        publisher = {'name': '示例官方号', 'biz': 'YWJj==', 'scope': '本校相关'}
        self.assertIsNone(publisher_for(soup, url, {'wechatAccounts': [{**publisher, 'biz': 'unverified'}]}))
        self.assertEqual(publisher_for(soup, url, {'wechatAccounts': [publisher]}), publisher)

    def test_canonical_urls_require_https_and_valid_authority(self):
        self.assertFalse(canonical_url('https://www.mcm.edu.cn@example.org:555/'))
        self.assertFalse(canonical_url('http://www.sz.gov.cn/'))
        self.assertEqual(canonical_url('https://www.sz.gov.cn/?utm_source=demo#sub'), 'https://www.sz.gov.cn/')

    def test_official_notice_creates_a_new_entry(self):
        soup = BeautifulSoup('''<h1>2027 年深圳大学生算法竞赛报名通知</h1><article>
          <p>参赛对象：高校在读本科生。</p><p>报名时间：2026年12月1日至2027年1月8日。</p>
          <p>比赛时间：2027年1月10日。</p><a href="/official/signup">报名入口</a></article>''', 'html.parser')
        url = 'https://www.sz.gov.cn/example.htm'
        row, _, issue = build_contest(soup, url, '', {'name': '深圳市政府', 'scope': '深圳本地'})
        self.assertIsNone(issue)
        self.assertEqual(row['officialDeadline']['value'], '2027-01-08')
        self.assertEqual(row['registrationUrl'], 'https://www.sz.gov.cn/official/signup')
        self.assertEqual(row['category'], '计算机与 AI')

    def test_all_sources_unreachable_preserves_last_good_snapshot(self):
        seed = json.loads((ROOT / 'config/seed.json').read_text(encoding='utf-8'))
        prior = {**seed, 'mode': 'live', 'updatedAt': '2026-12-01T09:00:00+08:00'}
        (ROOT / 'build').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / 'build') as temp:
            location = Path(temp)
            state = location / 'state.json'
            state.write_text(json.dumps(prior), encoding='utf-8')
            args = Mock(seed_only=False, no_search=True, output=location / 'out', state=state, report=location / 'review.json')
            with patch('scripts.collect.fetch', side_effect=requests.ConnectionError):
                run(args)
            result = json.loads(state.read_text(encoding='utf-8'))
            self.assertEqual(prior['updatedAt'], result['updatedAt'])
            self.assertEqual('partial', result['mode'])
            self.assertEqual({x['id']: x for x in prior['contests']}, {x['id']: x for x in result['contests']})


if __name__ == '__main__':
    unittest.main()
