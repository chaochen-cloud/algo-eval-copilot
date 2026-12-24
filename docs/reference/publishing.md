# 维护与发布帮助站

帮助站使用 VitePress（基于 Vite），从 `docs/` 中的 Markdown 生成静态 HTML。它不依赖评测服务、SQLite、Agent 或模型密钥，也不会将 `workspace/` 打包上线。

## 本地开发与预览

在仓库根目录运行：

```bash
npm ci
npm run docs:dev
```

打开 [本地帮助站](http://127.0.0.1:4174)。修改 `docs/guide/` 或 `docs/reference/` 下的 Markdown 后会自动更新预览；导航、侧栏、站点设置在 `docs/.vitepress/config.mts`。

生产构建和预览（先停止文档开发服务器，两者默认共用端口）：

```bash
npm run docs:build
npm run docs:preview
```

构建产物在 `docs/.vitepress/dist/`，无需提交。新增页面时，把入口加入侧栏；文章间优先使用相对 Markdown 链接，避免依赖站点部署在域名根路径。

## 模拟 GitHub Pages 仓库子路径

GitHub Pages 的项目站点通常挂在 `/<仓库名>/`，不是网页的根路径。可以先用下面的命令模拟：

```bash
DOCS_BASE_PATH=/algo-eval-copilot/ npm run docs:build
DOCS_BASE_PATH=/algo-eval-copilot/ npm run docs:preview
```

打开 [子路径预览](http://127.0.0.1:4174/algo-eval-copilot/)，检查首页、文章深链接、搜索和静态资源。实际发布时由 GitHub Pages 设置提供路径，无需把仓库名写死在配置里。

## 发布到 GitHub Pages

1. 把项目文件推送到你的 GitHub 仓库，确保 `.github/workflows/docs-pages.yml` 在默认分支上。
2. 在仓库 **Settings → Pages → Build and deployment**，将 **Source** 选为 **GitHub Actions**。不需要另外建立 `gh-pages` 分支。
3. 打开 **Actions → Publish Help Site → Run workflow**，选默认分支并启动。仓库如有环境审批规则，按 GitHub 提示处理。
4. 在成功的工作流运行页打开 `github-pages` 环境给出的 URL。检查首页和一条深链接能否直接打开，并测试搜索。

工作流只在手动触发时发布；普通推送不会上线。发布产物只取自 `docs/.vitepress/dist/`。文档源文件本身也会公开到站点，提交示例之前请检查是否含有真实评测数据、聊天记录、内部地址或密钥。
