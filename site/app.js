(() => {
  const byId = id => document.getElementById(id);
  const elements = { query: byId('query'), category: byId('category'), status: byId('status'), results: byId('results') };
  const data = window.RADAR_DATA;
  const snapshot = data && Array.isArray(data.contests) ? data : null;
  const timeZone = 'Asia/Shanghai';
  const shortDate = new Intl.DateTimeFormat('zh-CN', { timeZone, year: 'numeric', month: 'long', day: 'numeric' });
  const fullDate = new Intl.DateTimeFormat('zh-CN', { timeZone, year: 'numeric', month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  const stateLabels = { open: '报名中', unknown: '待确认', future: '尚未开始', closed: '已截止或往届' };

  function node(tag, text, className) {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (className) el.className = className;
    return el;
  }

  function link(label, url, className) {
    try {
      const parsed = new URL(url);
      if (parsed.protocol !== 'https:') return null;
      const element = node('a', label, className);
      element.href = parsed.href;
      element.target = '_blank';
      element.rel = 'noopener noreferrer';
      return element;
    } catch {
      return null;
    }
  }

  function epoch(value, endOfDay = false) {
    if (!value) return NaN;
    const clock = endOfDay ? '23:59:59.999' : '00:00:00';
    return Date.parse(value.length === 10 ? `${value}T${clock}+08:00` : value);
  }

  function formatDate(value) {
    return (value.length === 10 ? shortDate : fullDate).format(epoch(value));
  }

  function deadline(contest) {
    return Math.min(...[contest.campusDeadline, contest.officialDeadline]
      .map(item => epoch(item?.value, true)).filter(Number.isFinite));
  }

  function state(contest, now) {
    const cutoff = deadline(contest);
    if (cutoff < now || epoch(contest.eventEnd?.value || contest.eventStart?.value, true) < now && !Number.isFinite(cutoff)) return 'closed';
    if (epoch(contest.registrationStart?.value) > now) return 'future';
    if (contest.registrationUrl && (epoch(contest.registrationStart?.value) <= now || contest.registrationAnnounced === true) && Number.isFinite(cutoff)) return 'open';
    return 'unknown';
  }

  function dateRow(label, start, end) {
    const row = node('div');
    const value = node('dd');
    row.append(node('dt', label), value);
    if (!start) {
      value.textContent = '暂无已核实日期';
      value.className = 'pending';
      return row;
    }
    for (const [index, date] of [start, end].filter(Boolean).entries()) {
      if (index) value.append(document.createTextNode(' 至 '));
      const dateLink = link(formatDate(date.value), date.url);
      if (dateLink) dateLink.setAttribute('aria-label', `${label} ${dateLink.textContent}，打开证据来源`);
      value.append(dateLink || document.createTextNode(formatDate(date.value)));
    }
    return row;
  }

  function renderContest(contest, status) {
    const entry = node('article', null, 'contest');
    entry.dataset.contest = contest.id;
    const information = node('div');
    const tags = node('div', null, 'tags');
    const badge = node('span', stateLabels[status], 'tag');
    badge.dataset.state = status;
    tags.append(node('span', contest.category, 'tag'), node('span', contest.scope, 'tag'), badge);
    information.append(tags, node('h3', contest.title), node('p', contest.summary));
    const eligibility = node('p');
    eligibility.append(node('strong', '参赛资格 '), document.createTextNode(contest.eligibility));
    information.append(eligibility);
    if (contest.team) {
      const team = node('p');
      team.append(node('strong', '组队要求 '), document.createTextNode(contest.team));
      information.append(team);
    }
    const links = node('div', null, 'links');
    const registration = contest.registrationUrl && status !== 'closed' && link(contest.registrationLabel || '前往报名', contest.registrationUrl, 'primary');
    const original = link('查看发布原文', contest.source.url);
    if (registration) links.append(registration);
    if (original) links.append(original);
    information.append(links);
    const dates = node('dl', null, 'timing');
    dates.append(dateRow('本校截止', contest.campusDeadline), dateRow('组委会截止', contest.officialDeadline), dateRow('比赛时间', contest.eventStart, contest.eventEnd));
    entry.append(information, dates);
    return entry;
  }

  function render() {
    const keywords = elements.query.value.normalize('NFKC').trim().toLowerCase().split(/\s+/).filter(Boolean);
    const now = Date.now();
    const matches = snapshot.contests.map(contest => ({ contest, status: state(contest, now) })).filter(({ contest, status }) => {
      const content = [contest.title, contest.category, contest.scope, contest.summary, contest.eligibility, ...(contest.keywords || [])].join(' ').normalize('NFKC').toLowerCase();
      const choice = elements.status.value;
      const visible = choice === 'all' || (choice === 'current' ? status !== 'closed' : status === choice);
      return visible && (!elements.category.value || elements.category.value === contest.category) && keywords.every(word => content.includes(word));
    });
    matches.sort((a, b) => Number(a.status === 'closed') - Number(b.status === 'closed') || deadline(a.contest) - deadline(b.contest) || a.contest.title.localeCompare(b.contest.title, 'zh-CN'));
    byId('result-count').textContent = `${matches.length} 项赛事`;
    const rows = matches.map(({ contest, status }) => renderContest(contest, status));
    elements.results.replaceChildren(...(rows.length ? rows : [node('p', '没有匹配的比赛。可以试试其他关键词，或切换报名状态。', 'notice')]));
  }

  if (!snapshot) {
    byId('update-note').textContent = '赛事数据暂不可用';
    const notice = byId('load-note');
    notice.hidden = false;
    notice.textContent = '赛事数据载入失败。请刷新页面后重试。';
    for (const field of [elements.query, elements.category, elements.status]) field.disabled = true;
    return;
  }
  const updated = snapshot.updatedAt ? fullDate.format(epoch(snapshot.updatedAt)) : '暂无';
  byId('update-note').textContent = snapshot.mode === 'seed' ? `公告核验快照 · ${updated}` : `最近更新 · ${updated}${snapshot.mode === 'partial' ? ' · 部分来源未更新' : ''}`;
  for (const category of [...new Set(snapshot.contests.map(item => item.category))].sort((a, b) => a.localeCompare(b, 'zh-CN'))) {
    const option = node('option', category);
    option.value = category;
    elements.category.append(option);
  }
  document.querySelector('.filters').addEventListener('submit', event => event.preventDefault());
  elements.query.addEventListener('input', render);
  elements.category.addEventListener('change', render);
  elements.status.addEventListener('change', render);
  render();
})();
