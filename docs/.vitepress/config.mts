import { defineConfig } from 'vitepress'

const basePath = (process.env.DOCS_BASE_PATH ?? '').replace(/^\/+|\/+$/g, '')
const base = basePath ? `/${basePath}/` : '/'

export default defineConfig({
  lang: 'zh-CN',
  title: 'AlgoEval Copilot',
  description: '算法效果评测工作台：评测数据、评测配置、评测执行、评测报告与本地 Agent 使用指南。',
  base,
  head: [['link', { rel: 'icon', type: 'image/svg+xml', href: `${base}logo.svg` }]],
  themeConfig: {
    logo: '/logo.svg',
    nav: [
      { text: '快速上手', link: '/guide/getting-started' },
      { text: '评测指南', link: '/guide/evaluation', activeMatch: '^/guide/(evaluation|reports)' },
      { text: 'Agent', link: '/guide/agent' },
      { text: '参考', link: '/reference/cli', activeMatch: '^/reference/' },
    ],
    sidebar: [
      {
        text: '用户指南',
        items: [
          { text: '快速上手', link: '/guide/getting-started' },
          { text: '配置并运行评测', link: '/guide/evaluation' },
          { text: '评测报告与导出', link: '/guide/reports' },
          { text: '使用本地 ACP Agent', link: '/guide/agent' },
        ],
      },
      {
        text: '参考与维护',
        items: [
          { text: 'evalctl 命令参考', link: '/reference/cli' },
          { text: '常见问题', link: '/reference/troubleshooting' },
          { text: '维护与发布帮助站', link: '/reference/publishing' },
        ],
      },
    ],
    outline: { level: [2, 3], label: '本页目录' },
    docFooter: { prev: '上一篇', next: '下一篇' },
    returnToTopLabel: '返回顶部',
    sidebarMenuLabel: '文档导航',
    darkModeSwitchLabel: '外观',
    lightModeSwitchTitle: '切换到浅色模式',
    darkModeSwitchTitle: '切换到深色模式',
    search: {
      provider: 'local',
      options: {
        translations: {
          button: { buttonText: '搜索文档', buttonAriaLabel: '搜索文档' },
          modal: {
            displayDetails: '显示详情',
            resetButtonTitle: '清除搜索',
            backButtonTitle: '关闭搜索',
            noResultsText: '未找到相关内容',
            footer: { selectText: '选择', navigateText: '切换', closeText: '关闭' },
          },
        },
      },
    },
    footer: { message: '这是静态帮助站。评测工作台、Agent 和数据均在你自己的环境中运行或保存。' },
  },
})
