# ant-alignment-blog-rss

[Anthropic Alignment Science Blog](https://alignment.anthropic.com/) 的非官方 Atom 订阅源。原网站没有提供 RSS。

**订阅地址：** `https://wang-songbo.github.io/ant-alignment-blog-rss/feed.xml`

[`feeds.opml`](https://wang-songbo.github.io/ant-alignment-blog-rss/feeds.opml) 可一次导入本源和 [Transformer Circuits](https://transformer-circuits.pub/feed.xml) 的官方源。

## 工作方式

GitHub Actions 每小时运行一次 [`scripts/build_feed.py`](scripts/build_feed.py)：

1. 读取博客首页列表（博客文章和论文链接都会收录）。
2. 对新出现的文章，读取一次文章页，取出作者、配图和发布日期（如果页面上有）。
3. 在 `state/posts.json` 里记下每篇文章第一次被发现的时间。
4. 生成 `docs/feed.xml`；只有内容变化时才提交并重新部署 GitHub Pages。

**日期规则**（博客首页只标到月份）：

- 文章页带 `publishedDate` 的，用这个日期；
- 否则用第一次被发现的时间（精确到小时内）；
- 建源之前就已存在的旧文章，用所在月份内的一个时间，保持首页上的先后顺序。

如果首页结构变化导致解析出的条目少于 20 条，脚本会报错退出，不会发布空的订阅源。

## 注意

- GitHub 会在公开仓库连续 60 天没有活动后暂停定时任务。workflow 每次运行都会通过 API 重新启用自己（Keepalive 步骤），避免被暂停。
- 本仓库使用 SHA-256 对象格式，`actions/checkout` 不支持，因此 workflow 里用 `git clone` 检出。
- 本源只包含标题、摘要、作者和链接，正文请在原网站阅读。内容版权归 Anthropic 及原作者所有，本项目与 Anthropic 无关。

本地运行：

```sh
pip install beautifulsoup4 lxml
python scripts/build_feed.py
```
