# 深院竞赛雷达

独立 Vibe Coding 小项目，面向天大深圳同学。用关键词、类别和报名状态查找比赛，核对参赛资格、最早适用的截止和报名入口。赛事时间按北京时间显示，每个已核实的日期都可跳转到发布依据。

- 本地打开 `site/index.html`，直接使用随源码附带的公告核验快照。
- [线上竞赛目录](https://taiverdus.github.io/contest-radar/)
- [迭代报告与主页方法迁移](evidence/iteration.md)
- [同学试用与复测记录](evidence/feedback.md)

## 本地采集

```powershell
python -m pip install -r requirements.txt
python scripts/collect.py --no-search
python -m unittest discover -s tests -v
```

采集器写入 `site/contests.json` 和 `site/data.js`。JS 包装用于支持直接打开本地网页。两份文件由同一份快照生成。`build/state.json` 用于保留上次的数据，`build/review.json` 记录来源检查和候选。`python scripts/collect.py --seed-only` 可用 `config/seed.json` 重建本地快照。

## 线上运行

仓库的 **Settings → Pages → Source** 选择 **GitHub Actions**。工作流由推送、手动运行和每日北京时间 **07:15** 的计划触发。GitHub 的定时任务可能延迟。Actions 的 `source-review` 附件可查看候选，不会随网站部署。Actions 缓存能在后续运行保留上次的快照，缓存失效会从版本库的人工核验数据恢复。

在 **Settings → Secrets and variables → Actions** 新增 `SEARCH1API_KEY`，即可开启百度和微信公众号搜索。当前配置每天发出四次搜索请求。密钥缺失或额度用完时，固定来源继续运行，页面会显示部分来源未更新。可从 [Search1API 控制台](https://app.s1.dev/) 获取试用密钥。

## 维护来源与日期

- `config/sources.json` 保存公开公告入口、已登记机构和搜索关键词。微信公众号自动发布需要核对原文中的账号稳定标识 `biz` 和账号名称，并将两者登记在 `wechatAccounts`。当前清单等待首个官方文章核验。学院官网已确认账号名称「天津大学深圳学院」，[见校方公告](https://sz.tju.edu.cn/info/1811/5371.htm)。
- 经核实的公开文章可加入 `config/reviews.json` 的 `additionalArticles`。`urls` 可按公告 URL 设置 `ignore` 或 `contestId`，用来处理非报名通知和已有赛事的补充公告。
- 校内截止必须有适用于天大深圳的证据。搜索结果摘要只用于找原文。发现冲突时，先保留上次发布的日期，在维护清单核实后改 `config/seed.json`。未公布或无法可靠抽取的日期保持空白。

参考项目与取舍见[迭代报告](evidence/iteration.md)。
