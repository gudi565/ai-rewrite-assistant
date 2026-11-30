const app = getApp()
const { extract } = require('../../utils/api')

Page({
  data: {
    urlInput: '',
    balance: null,
    freeLeft: null,
    loading: false,
  },

  onLoad() {
    this._onSummary = (s) => this.setData({ balance: s.balance, freeLeft: s.free_left })
    app.onSummaryUpdate(this._onSummary)
  },

  onUnload() {
    app.offSummaryUpdate(this._onSummary)
  },

  onShow() {
    app.ensureLogin().catch(() => {})
  },

  onUrlInput(e) {
    this.setData({ urlInput: e.detail.value })
  },

  // 粘贴链接抓取原文
  onExtract() {
    const url = this.data.urlInput.trim()
    if (!url) {
      wx.showToast({ title: '请先粘贴文章链接', icon: 'none' })
      return
    }
    const ok = /^https?:\/\/(m\.toutiao\.com|www\.toutiao\.com|mp\.weixin\.qq\.com)\//.test(url)
    if (!ok) {
      wx.showToast({ title: '暂支持头条/公众号文章链接', icon: 'none' })
      return
    }
    if (this.data.loading) return
    this.setData({ loading: true })
    wx.showLoading({ title: '抓取原文中…', mask: true })
    extract(url)
      .then((data) => {
        wx.hideLoading()
        this.setData({ loading: false })
        if (data.fetch_mode === 'manual_needed') {
          // 抓取失败：切手动粘贴兜底（此路永远可用）
          wx.showModal({
            title: '自动抓取失败',
            content: (data.reason || '该链接暂不支持自动抓取') + '，已为你切换手动粘贴',
            confirmText: '手动粘贴',
            success: (r) => {
              if (r.confirm) {
                wx.navigateTo({ url: '/pages/material/material?mode=manual&url=' + encodeURIComponent(url) })
              }
            },
          })
          return
        }
        // 成功：去素材确认页
        wx.navigateTo({ url: '/pages/material/material?mode=auto&id=' + data.material_id })
      })
      .catch(() => {
        wx.hideLoading()
        this.setData({ loading: false })
      })
  },

  // 手动粘贴入口（无链接也可直接用）
  goManual() {
    wx.navigateTo({ url: '/pages/material/material?mode=manual' })
  },

  goHot() {
    wx.switchTab({ url: '/pages/hot/hot' })
  },
})
