const { getHotboard } = require('../../utils/api')

const TABS = [
  { key: 'all', name: '全部' },
  { key: '热点', name: '热点' },
  { key: '财经', name: '财经' },
  { key: '情感', name: '情感' },
  { key: '文旅', name: '文旅' },
  { key: '三农', name: '三农' },
  { key: '科技', name: '科技' },
  { key: '娱乐', name: '娱乐' },
  { key: '体育', name: '体育' },
  { key: '社会', name: '社会' },
]

Page({
  data: {
    tabs: TABS,
    activeTab: 'all',
    topics: [],
    updatedAt: '',
    loading: false,
  },

  onShow() {
    this.load(this.data.activeTab)
  },

  onPullDownRefresh() {
    this.load(this.data.activeTab, true)
  },

  onTabChange(e) {
    const tab = e.currentTarget.dataset.tab
    this.setData({ activeTab: tab })
    this.load(tab)
  },

  load(tab, isRefresh) {
    if (this.data.loading) return
    this.setData({ loading: true })
    getHotboard(tab)
      .then((data) => {
        const topics = data.topics.map((t) => ({
          ...t,
          hotText: t.hot_value >= 10000 ? (t.hot_value / 10000).toFixed(0) + '万' : String(t.hot_value),
        }))
        this.setData({ topics, updatedAt: data.updated_at, loading: false })
        if (isRefresh) wx.stopPullDownRefresh()
      })
      .catch(() => {
        this.setData({ loading: false })
        if (isRefresh) wx.stopPullDownRefresh()
      })
  },

  // 点词条：与网页版一致的弹窗——复制词条去搜索，或直接以话题为素材改写
  onTopicTap(e) {
    const { title } = e.currentTarget.dataset
    wx.showModal({
      title,
      content: '可以复制词条去头条搜索相关文章，或直接以该话题为素材开始改写',
      confirmText: '以此话题改写',
      cancelText: '复制词条',
      success: (res) => {
        if (res.confirm) {
          // 话题直改：预填词条标题，正文由用户补充
          wx.navigateTo({
            url: '/pages/material/material?mode=manual&topic=' + encodeURIComponent(title),
          })
        } else if (res.cancel) {
          wx.setClipboardData({ data: title })
        }
      },
    })
  },
})
