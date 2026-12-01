"""Collect competition notices and publish only fields with traceable evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
CHINA = timezone(timedelta(hours=8))
FIELDS = ('registrationStart', 'campusDeadline', 'officialDeadline', 'eventStart', 'eventEnd')
COMPETITION = re.compile(r'竞赛|大赛|挑战赛|邀请赛|黑客松|MCM/ICM', re.I)
NOTICE = re.compile(r'报名|申报|征集|参赛|规程|第一次通知|启动|延期|延长|赛程|实施方案|比赛通知')
NON_ENTRY = re.compile(r'获奖|评审结果|征题|讲评|招募志愿者|赛题发布|招生|训练营|集训|工作会议|相似度|违规')
EDITION = re.compile(r'20[2-9][0-9]|第[一二三四五六七八九十百零〇两\d]+届')
STUDENT = re.compile(r'本科生|高职|在校[大学学生]+|在读[大学学生]+|高校[在读学本科]+|大学生|undergraduate', re.I)
DATE_TEXT = r'(?:20[2-9]\d[-年/.]\s*)?\d{1,2}(?:[-月/.]\s*)\d{1,2}(?:日|号)?(?:\s*(?:\d{1,2}[:：]\d{2}|\d{1,2}\s*[时点](?:\s*\d{1,2}\s*分)?))?'
DATE_AT_START = re.compile(r'^\s*(' + DATE_TEXT + ')')
DATE_PAIR = re.compile(r'^\s*(' + DATE_TEXT + r')\s*(?:至|到|—|–|~|～|--| - )\s*(' + DATE_TEXT + r')')
DATE_PARTS = re.compile(r'(?:(20[2-9]\d)[-年/.]\s*)?(\d{1,2})[-月/.]\s*(\d{1,2})(?:日|号)?\s*(?:(\d{1,2})[:：](\d{2})|(\d{1,2})\s*[时点](?:\s*(\d{1,2})\s*分)?)?')
MAX_BYTES = 2_000_000
API = 'https://api.search1api.com/search'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, encoding='utf-8', newline='\n', delete=False, suffix='.tmp') as handle:
        handle.write(text)
    os.replace(handle.name, path)


def dump(payload):
    return json.dumps(payload, ensure_ascii=False, indent=2) + '\n'


def canonical_url(value):
    try:
        parts = urlsplit(value)
        if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password or parts.port not in (None, 443):
            return ''
        query = parse_qs(parts.query)
        cleaned = parts.query
        if parts.hostname == 'mp.weixin.qq.com' and all(key in query for key in ('__biz', 'mid', 'idx', 'sn')):
            cleaned = urlencode({key: query[key][0] for key in ('__biz', 'mid', 'idx', 'sn')})
        elif parts.hostname != 'weixin.sogou.com' and all(key.startswith('utm_') or key in ('from', 'source') for key in query):
            cleaned = ''
        return urlunsplit(('https', parts.hostname.lower(), parts.path or '/', cleaned, ''))
    except (TypeError, ValueError):
        return ''


def host(url):
    return urlsplit(url).hostname


def fetch(session, url, allowed):
    """Only retrieve public HTTPS URLs from explicitly configured domains."""
    for _ in range(4):
        if not url or host(url) not in allowed:
            raise ValueError('redirect or URL outside approved domains')
        with session.get(url, timeout=(7, 14), allow_redirects=False, stream=True) as response:
            if response.is_redirect:
                url = canonical_url(urljoin(url, response.headers['Location']))
                continue
            response.raise_for_status()
            if 'text/html' not in response.headers.get('Content-Type', '').lower():
                raise ValueError('unsupported document type')
            body = bytearray()
            for chunk in response.iter_content(32_768):
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise ValueError('document exceeds size limit')
            encoding = response.encoding
            if encoding and encoding.lower() in ('iso-8859-1', 'latin-1'):
                encoding = None
            return url, BeautifulSoup(bytes(body), 'html.parser', from_encoding=encoding)
    raise ValueError('too many redirects')


def clean(text):
    return re.sub(r'\s+', ' ', text.replace('\u200b', '').replace('\xa0', ' ')).strip()


def page_parts(soup, hint=''):
    header = soup.select_one('#activity-name, .news-title, .tit h1, h1, .v_news_content_title')
    og = soup.find('meta', property='og:title')
    title = clean(header.get_text(' ', strip=True)) if header else clean(og.get('content', '')) if og else clean(hint)
    if not title and soup.title:
        title = clean(soup.title.get_text(' ', strip=True).split(' - ')[0])
    article = soup.select_one('#js_content, #vsb_content, #zoom, #contentText, .v_news_content, .TRS_Editor, .article-content, article, main') or soup.body or soup
    blocks = [clean(text) for text in article.stripped_strings]
    lines = [clean(item.get_text(' ', strip=True)) for item in article.select('p, li, td')]
    return title, list(dict.fromkeys(line for line in [*lines, *blocks] if 3 <= len(line) <= 4000)), article


def relevant(title):
    return bool(COMPETITION.search(title) and NOTICE.search(title) and not NON_ENTRY.search(title))


def normalize_title(title):
    title = re.sub(r'^关于(?:组织)?(?:报名参加|举办|开展|组织参加|参加|组织)?', '', title)
    title = re.sub(r'(?:的)?(?:参赛|报名|第一[次轮]|补充|延期)?通知$', '', title)
    return re.sub(r'[^\w\u4e00-\u9fff]', '', title).lower()


def to_iso(text, reference=None):
    match = DATE_PARTS.fullmatch(text.strip())
    if not match:
        return None
    year, month, day, hour, minute, hour_cn, minute_cn = match.groups()
    if not year and reference is None:
        return None
    try:
        parsed = date(int(year or reference.year), int(month), int(day))
        if not year and abs((parsed - reference).days) > 185:
            return None
        if hour or hour_cn:
            return datetime(parsed.year, parsed.month, parsed.day, int(hour or hour_cn), int(minute or minute_cn or 0), tzinfo=CHINA).isoformat()
        return parsed.isoformat()
    except ValueError:
        return None


def published_date(soup, lines):
    for meta in soup.select('meta[property="article:published_time"], meta[name="PubDate"], meta[name="publishdate"]'):
        value = meta.get('content', '')[:10]
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    for line in lines[:100]:
        match = re.search(r'(?:发布日期|发布时间|信息提供日期)\s*[:：]\s*(' + DATE_TEXT + ')', line)
        if match:
            value = to_iso(match[1])
            if value:
                return date.fromisoformat(value[:10])
    return None


def extract_dates(lines, url, campus=False, reference=None):
    candidates = {field: set() for field in FIELDS}

    def add(field, token, base=reference):
        value = to_iso(token, base)
        if value:
            candidates[field].add(value)

    for raw in lines:
        if re.search(r'纽约时间|美东时间|北京时间以外|EST|EDT|UTC|GMT', raw, re.I):
            continue
        for line in re.split(r'[；;。\n]|(?<=[日时分\d])[，,](?=\s*[^0-9])', raw):
            line = re.sub(r'^\s*(?:[一二三四五六七八九十]+、|[（(][一二三四五六七八九十0-9]+[）)]|\d+[.、])\s*', '', line).strip()
            label = re.match(r'^(?P<label>(?:(?:校内|本校|学校|组委会|全国)(?:统一)?)?(?:报名|项目申报|比赛|竞赛)(?:截止日期|截止时间|时间|日期|截止|开始)?)(?:为|是)?\s*[:：]?\s*', line)
            if not label or label.end() == len(line):
                continue
            name = label['label']
            rest = line[label.end():].removeprefix('北京时间').lstrip('：: ')
            pair = DATE_PAIR.match(rest)
            first = DATE_AT_START.match(rest)
            if not first:
                end_only = re.match(r'^(?:即日起至|即日起到|截至|截止至|截止到)\s*(' + DATE_TEXT + ')', rest)
                if end_only and ('报名' in name or '申报' in name) and not campus:
                    add('officialDeadline', end_only[1])
                continue
            local = name.startswith(('校内', '本校', '学校'))
            national = name.startswith(('组委会', '全国'))
            if '报名' in name or '申报' in name:
                cutoff = 'campusDeadline' if campus and local else 'officialDeadline' if not local and (not campus or national) else None
                if pair and cutoff:
                    add('registrationStart', pair[1])
                    start = to_iso(pair[1], reference)
                    add(cutoff, pair[2], date.fromisoformat(start[:10]) if start else reference)
                elif '截止' in name and cutoff:
                    add(cutoff, first[1])
                elif '开始' in name and not campus:
                    add('registrationStart', first[1])
            elif ('时间' in name or '开始' in name or '日期' in name) and not ('截止' in name or local):
                add('eventStart', first[1])
                if pair:
                    start = to_iso(pair[1], reference)
                    add('eventEnd', pair[2], date.fromisoformat(start[:10]) if start else reference)

    conflicts = [field for field, values in candidates.items() if len(values) > 1]
    fields = {field: {'value': values.pop(), 'url': url} for field, values in candidates.items() if len(values) == 1}
    for start, end in (('registrationStart', 'officialDeadline'), ('registrationStart', 'campusDeadline'), ('eventStart', 'eventEnd')):
        if start in fields and end in fields and fields[start]['value'][:10] > fields[end]['value'][:10]:
            conflicts.append(end)
    return fields, conflicts


def comap_notice(url, lines):
    content = ' '.join(lines)
    year = re.search(r'(20\d{2}) Contest Dates and Times', content)
    if not year or 'undergraduate' not in content.lower():
        return None
    year = year[1]
    details = {}
    patterns = {'officialDeadline': 'Registration Deadline', 'eventStart': 'Contest Starts', 'eventEnd': 'Contest Ends'}
    for field, label in patterns.items():
        match = re.search(rf'{label}\s*:\s*(?:Before )?(\d{{1,2}}:\d{{2}})\s*([ap])\.?m\.?\s*EST on \w+,?\s+([A-Z][a-z]+ \d{{1,2}}, {year})', content, re.I)
        if not match:
            return None
        local = datetime.strptime(f'{match[3]} {match[1]} {match[2]}M', '%B %d, %Y %I:%M %p')
        details[field] = {'value': local.replace(tzinfo=timezone(timedelta(hours=-5))).astimezone(CHINA).isoformat(), 'url': url}
    return {
        'id': f'comap-mcm-icm-{year}', 'title': f'{year} COMAP 数学建模竞赛（MCM/ICM）',
        'category': '数学建模', 'scope': '国际开放', 'summary': '用数学模型解决开放问题，在比赛期间完成一份英文报告。',
        'eligibility': '本科及以下在读，同一学校。队伍须有本校指导人员。', 'team': '1–3 人，由指导人员注册队伍。',
        'keywords': ['美赛', '数模', 'MCM', 'ICM'], 'source': {'name': 'COMAP 竞赛规则', 'url': url},
        'registrationUrl': 'https://www.contest.comap.com/undergraduate/contests/mcm/register.php',
        'registrationLabel': '指导人员报名入口', 'registrationAnnounced': True, **details,
    }


def publisher_for(soup, url, config):
    if host(url) != 'mp.weixin.qq.com':
        return config['publishers'].get(host(url))
    account_id = re.search(r'''(?:var\s+)?(?:biz|ct_biz)\s*=\s*["']([\w=+/\-]+)''', str(soup))
    account_name = soup.select_one('#js_name, #profileBt a, .rich_media_meta_nickname')
    if not account_id or not account_name:
        return None
    for entry in config['wechatAccounts']:
        if account_id[1] == entry['biz'] and clean(account_name.get_text(' ', strip=True)) == entry['name']:
            return entry
    return None


def registered_link(article, url):
    for anchor in article.select('a[href]'):
        if not re.fullmatch(r'(?:参赛|竞赛|正式|官方|在线|网上|赛事|点击|大赛)*(?:报名|注册|申报)(?:入口|系统|平台|网址|链接|系统入口|页面|通道)?', clean(anchor.get_text(' ', strip=True))):
            continue
        target = canonical_url(urljoin(url, anchor['href']))
        if target and host(target) == host(url) and target != url:
            return target
    return None


def build_contest(soup, url, hint, publisher):
    title, lines, article = page_parts(soup, hint)
    if host(url) in ('www.contest.comap.com', 'contest.comap.com') and urlsplit(url).path.endswith('/mcm/instructions.html'):
        item = comap_notice(url, lines)
        return item, title, None if item else 'COMAP 赛程格式需要复核'
    if not relevant(title):
        return None, title, None
    if not EDITION.search(title):
        return None, title, '未确认赛事届次'
    eligibility = next((line for line in lines if len(line) <= 170 and re.search(r'^(?:[^。]{0,8})?(?:参赛资格|参赛对象|报名对象|参赛条件|报名条件)\s*[:：]', line) and STUDENT.search(line)), None)
    if not eligibility:
        eligibility = next((line for line in lines if len(line) <= 145 and re.search(r'(?:面向|限|欢迎|参赛对象为|报名对象为)\s*(?:全国|全日制|各|全体|普通|中国|深圳|广东|高校|高等院校|全校|本校|我校|在校|在读|本科)', line) and STUDENT.search(line)), None)
    if not eligibility or re.search(r'仅限研究生|研究生专场|仅面向研究生|硕士研究生招生', eligibility):
        return None, title, '本科生适用范围需要复核'
    scope = publisher['scope']
    if scope != '本校相关' and re.search(r'仅限本校|限我校|本校学生|我校学生', eligibility):
        return None, title, '适用学校需要复核'
    fields, conflicts = extract_dates(lines, url, scope == '本校相关', published_date(soup, lines))
    if conflicts:
        return None, title, '公告内日期冲突：' + ', '.join(conflicts)
    if not fields:
        return None, title, '正文未发现可可靠抽取的日期'
    # A single generic announcement may contain dates for multiple tracks under one title.
    if re.search(r'\d+个赛道|各赛道(?:报名|时间)|分赛道报名', ' '.join(lines)):
        return None, title, '多赛道公告需要拆分核对'
    team = next((line for line in lines if len(line) <= 115 and re.search(r'组队要求|每队[限至最由]|组队人数|可个人或组队', line)), None)
    description = next((line for line in lines if 18 <= len(line) <= 105 and re.search(r'旨在|面向.{0,30}征集|围绕.{0,30}开展', line)), '赛事内容与参赛流程见发布原文。')
    if re.search(r'数学建模|数模', title):
        category = '数学建模'
    elif re.search(r'计算机|软件|编程|人工智能|算法|蓝桥杯|黑客松|网络安全|机器人', title):
        category = '计算机与 AI'
    elif re.search(r'创新|创业|三创', title):
        category = '创新创业'
    else:
        category = '其他'
    identifier = 'notice-' + hashlib.sha256(normalize_title(title).encode()).hexdigest()[:16]
    result = {
        'id': identifier, 'title': title, 'category': category, 'scope': scope,
        'summary': description, 'eligibility': re.sub(r'^(?:参赛资格|参赛对象|报名对象|参赛条件|报名条件)\s*[:：]\s*', '', eligibility),
        'source': {'name': publisher['name'], 'url': url}, **fields,
    }
    if team:
        result['team'] = re.sub(r'^组队要求\s*[:：]\s*', '', team)
    registration = registered_link(article, url)
    if registration:
        result['registrationUrl'] = registration
    return result, title, None


def listing(soup, url):
    candidates = {}
    for element in soup.select('a[href]'):
        title = clean(element.get('title') or element.get_text(' ', strip=True))
        target = canonical_url(urljoin(url, element['href']))
        if target and host(target) == host(url) and target != url and 8 < len(title) < 160 and relevant(title):
            candidates.setdefault(target, title)
    return candidates


def search(session, key, engine, query):
    # Search previews are discovery hints. Official content is independently retrieved.
    with session.post(API, headers={'Authorization': f'Bearer {key}'}, timeout=(7, 15), allow_redirects=False,
                      json={'query': query, 'search_service': engine, 'max_results': 5, 'crawl_results': 0}) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError('unexpected search response')
        rows = response.json().get('results')
        if not isinstance(rows, list):
            raise ValueError('missing search results')
    return [(canonical_url(row.get('link')), clean(row.get('title') or '')) for row in rows[:5] if isinstance(row, dict)]


def merge_contest(entries, item, manual_id=None):
    target = manual_id or item['id']
    if target not in entries:
        item_title = normalize_title(item['title'])
        equal = [key for key, old in entries.items() if normalize_title(old['title']) == item_title]
        if len(equal) == 1 and not manual_id:
            target = equal[0]
        elif manual_id or len(equal) > 1 or any(SequenceMatcher(None, item_title, normalize_title(old['title'])).ratio() >= .80 for old in entries.values()):
            return '可能重复或已有不同赛道，请确认归属'
    old = entries.get(target, {})
    if any(old[field]['value'] != item[field]['value'] for field in FIELDS if field in old and field in item):
        return '与已发布日期冲突，待核对更正或赛道'
    # Keep reviewed or previously verified fields. Missing fields can be filled by a new notice.
    entries[target] = {**item, **old, 'id': target}
    return None


def site_snapshot(output, snapshot):
    document = dump(snapshot)
    write(output / 'contests.json', document)
    javascript = document.replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    write(output / 'data.js', 'window.RADAR_DATA = ' + javascript.strip() + ';\n')


def run(args):
    seed = read(ROOT / 'config' / 'seed.json')
    if args.seed_only:
        site_snapshot(args.output, seed)
        return
    config = read(ROOT / 'config' / 'sources.json')
    reviews = read(ROOT / 'config' / 'reviews.json')
    previous = read(args.state) if args.state.is_file() else seed
    reviewed = {item['id']: item for item in seed['contests']}
    entries = {item['id']: item for item in previous['contests']}
    for key, item in reviewed.items():
        entries[key] = {**entries.get(key, {}), **item}
    allowed = set(config['publishers']) | {'mp.weixin.qq.com', 'weixin.sogou.com'}
    candidates, failures, reviewed_queue, successes, verified = {}, {}, {}, [], []
    candidates.update({canonical_url(url): '' for url in reviews['additionalArticles'] if canonical_url(url)})
    session = requests.Session()
    session.headers['User-Agent'] = 'CompetitionRadar/1.0 (daily academic competition index)'

    def queue(url, title, reason):
        reviewed_queue[url] = {'url': url, 'title': title[:150], 'reason': reason}

    def process(url, soup, hint=''):
        if reviews['urls'].get(url, {}).get('ignore'):
            return
        publisher = publisher_for(soup, url, config)
        if publisher is None:
            queue(url, hint, '发布机构未确认')
            return
        contest, title, reason = build_contest(soup, url, hint, publisher)
        if contest:
            reason = merge_contest(entries, contest, reviews['urls'].get(url, {}).get('contestId'))
            if not reason:
                verified.append({'title': contest['title'], 'url': url,
                                 'dates': {field: contest[field]['value'] for field in FIELDS if field in contest}})
        if reason:
            queue(url, title, reason)

    for feed in config['feeds']:
        try:
            result_url, soup = fetch(session, canonical_url(feed['url']), allowed)
            if feed.get('listing'):
                candidates.update(listing(soup, result_url))
            else:
                process(result_url, soup)
            successes.append(feed['name'])
        except (ValueError, requests.RequestException) as error:
            failures[feed['name']] = type(error).__name__

    key = os.environ.get('SEARCH1API_KEY', '').strip()
    search_outcomes = {}
    for engine in ('baidu', 'wechat'):
        completed = 0
        if key and not args.no_search:
            for query in config['searchQueries']:
                try:
                    hits = search(session, key, engine, query)
                    completed += 1
                    for url, title in hits:
                        if url and relevant(title):
                            candidates.setdefault(url, title)
                except (ValueError, requests.RequestException) as error:
                    failures[f'搜索 {engine}'] = type(error).__name__
            search_outcomes[engine] = f'{completed}/{len(config["searchQueries"])}'
        else:
            search_outcomes[engine] = '手动跳过' if args.no_search else '未配置密钥'

    sought = 0
    for url, title in candidates.items():
        if host(url) not in allowed:
            queue(url, title, '发布机构未登记')
            continue
        if sought >= 30:
            queue(url, title, '达到本轮文章检查上限')
            continue
        sought += 1
        try:
            result_url, soup = fetch(session, url, allowed)
            process(result_url, soup, title)
        except (ValueError, requests.RequestException) as error:
            queue(url, title, '原文无法读取：' + type(error).__name__)

    now = datetime.now(CHINA).isoformat(timespec='seconds')
    did_update = bool(successes or entries != {item['id']: item for item in previous['contests']})
    if did_update:
        mode = 'partial' if failures or any(value != f'{len(config["searchQueries"])}/{len(config["searchQueries"])}' for value in search_outcomes.values()) else 'live'
    else:
        mode = 'seed' if previous['mode'] == 'seed' else 'partial'
    snapshot = {'updatedAt': now if did_update else previous['updatedAt'], 'mode': mode, 'contests': sorted(entries.values(), key=lambda item: item['id'])}
    site_snapshot(args.output, snapshot)
    write(args.state, dump(snapshot))
    report = {'checkedAt': now, 'fixedSourcesReached': successes, 'failures': failures,
              'search': search_outcomes, 'checkedArticles': sought, 'publicCount': len(entries),
              'verifiedArticles': verified, 'review': list(reviewed_queue.values())}
    write(args.report, dump(report))
    print(f'Published {len(entries)} entries, reached {len(successes)} fixed sources, queued {len(reviewed_queue)} candidates.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed-only', action='store_true', help='Build the manually verified snapshot without network access')
    parser.add_argument('--no-search', action='store_true', help='Check official sources without using search credits')
    parser.add_argument('--output', type=Path, default=ROOT / 'site')
    parser.add_argument('--state', type=Path, default=ROOT / 'build' / 'state.json')
    parser.add_argument('--report', type=Path, default=ROOT / 'build' / 'review.json')
    run(parser.parse_args())
