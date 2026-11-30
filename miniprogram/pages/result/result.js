const app = getApp()
const { getJob, regenTitles } = require('../../utils/api')

Page({
  data: {
    jobId: '',
    titles: [],
    content: '',
    similarity: null,
    similarityPct: 0,
    showSimilarityWarn: false,
    tierUsed: '',
    balance: null,
    costCredits: 0,
    regenUsed: false,
    regenerating: false,
    loading: true,
  },

  onLoad(options) {
    this.setData({ jobId: options.jobId })
    this.load()
  },

  load() {
    this.setData({ loading: true })
    getJob(this.data.jobId)
      .then((job) => {
        this.setData({ loading: false })
        if (job.status !== 'done') {
          wx.showToast({ title: '任务未完成', icon: 'none' })
          return
        }
        const sim = job.similarity || 0
        this.setData({
          titles: job.titles,
          content: job.content,
          similarity: sim,
          similarityPct: Math.round(sim * 100),
          showSimilarityWarn: sim > 0.6,
          tierUsed: job.tier_used,
          balance: job.balance,
          costCredits: job.cost_credits,
        })
      })
      .catch(() => this.setData({ loading: false }))
  },

  // 复制单个标题
  copyTitle(e) {
    const text = e.currentTarget.dataset.text
    wx.setClipboardData({ data: text })
  },

  copyContent() {
    wx.setClipboardData({ data: this.data.content })
  },

  // 一键复制标题（第一个）+ 正文
  copyAll() {
    const first = this.data.titles[0] || ''
    wx.setClipboardData({
      data: first + '\n\n' + this.data.content,
      success: () => wx.showToast({ title: '已复制标题+正文', icon: 'none' }),
    })
  },

  onRegen() {
    if (this.data.regenUsed || this.data.regenerating) return
    this.setData({ regenerating: true })
    regenTitles(this.data.jobId)
      .then((data) => {
        this.setData({ titles: data.titles, regenUsed: true, regenerating: false })
        wx.showToast({ title: '已换一批标题', icon: 'none' })
      })
      .catch(() => this.setData({ regenerating: false }))
  },

  goHome() {
    wx.switchTab({ url: '/pages/index/index' })
  },
})
