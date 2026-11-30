const { getHistory } = require('../../utils/api')

const STYLE_NAME = { toutiao: '头条', gzh: '公众号', xhs: '小红书' }

Page({
  data: {
    items: [],
    total: 0,
    page: 1,
    loading: false,
    noMore: false,
  },

  onShow() {
    this.setData({ items: [], page: 1, noMore: false })
    this.load(1)
  },

  onPullDownRefresh() {
    this.setData({ items: [], page: 1, noMore: false })
    this.load(1, true)
  },

  onReachBottom() {
    if (!this.data.noMore && !this.data.loading) {
      this.load(this.data.page + 1)
    }
  },

  load(page, isRefresh) {
    this.setData({ loading: true })
    getHistory(page)
      .then((data) => {
        const items = data.items.map((it) => ({
          ...it,
          styleName: STYLE_NAME[it.style] || it.style,
          displayTitle: it.titles && it.titles.length ? it.titles[0] : '（无标题）',
        }))
        this.setData({
          items: page === 1 ? items : this.data.items.concat(items),
          total: data.total,
          page,
          loading: false,
          noMore: this.data.items.length + items.length >= data.total || items.length < 20,
        })
        if (isRefresh) wx.stopPullDownRefresh()
      })
      .catch(() => {
        this.setData({ loading: false })
        if (isRefresh) wx.stopPullDownRefresh()
      })
  },

  // 点开记录：去结果页可再复制（仅已完成的）
  onItemTap(e) {
    const { jobId, status } = e.currentTarget.dataset
    if (status !== 'done') {
      wx.showToast({ title: '该任务未完成', icon: 'none' })
      return
    }
    wx.navigateTo({ url: '/pages/result/result?jobId=' + jobId })
  },
})
