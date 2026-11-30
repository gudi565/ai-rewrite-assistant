const app = getApp()

Page({
  data: {
    user: null,
    summary: null,
  },

  onLoad() {
    this._onSummary = (s) => this.setData({ summary: s })
    app.onSummaryUpdate(this._onSummary)
  },

  onUnload() {
    app.offSummaryUpdate(this._onSummary)
  },

  onShow() {
    app
      .ensureLogin()
      .then(() => this.setData({ user: app.globalData.user }))
      .catch(() => {})
  },

  goCredits() {
    wx.navigateTo({ url: '/pages/credits/credits' })
  },

  goSettings() {
    wx.navigateTo({ url: '/pages/settings/settings' })
  },
})
