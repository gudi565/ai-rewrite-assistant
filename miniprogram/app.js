// 全局逻辑：登录态管理与余额同步
const { login, getSummary } = require('./utils/api')

App({
  globalData: {
    user: null,
    summary: null, // { balance, free_left, expiry }
  },

  onLaunch() {
    // 首次启动：先弹《用户协议》《隐私保护指引》，同意后再登录（合规要求）
    if (!wx.getStorageSync('agreement_accepted')) {
      this.showAgreement()
      return
    }
    this.ensureLogin().catch(() => {
      // 启动瞬间断网等场景：留给页面 onShow 重试，不在此处弹错
    })
  },

  // 首次启动协议确认（蓝图 §2 登录引导）
  showAgreement() {
    wx.showModal({
      title: '用户协议与隐私保护',
      content: '请阅读并同意《用户协议》《隐私保护指引》。本产品为 AI 辅助创作工具，素材与改写结果留存 7 天后自动清理，生成内容由 AI 辅助生成。',
      confirmText: '同意并继续',
      cancelText: '不同意',
      success: (res) => {
        if (res.confirm) {
          wx.setStorageSync('agreement_accepted', 1)
          this.ensureLogin().catch(() => {})
        } else {
          wx.showModal({
            title: '需要同意协议',
            content: '同意《用户协议》《隐私保护指引》后才能使用本服务',
            confirmText: '重新查看',
            showCancel: false,
            success: () => this.showAgreement(),
          })
        }
      },
    })
  },

  // 静默登录（single-flight：并发调用共享同一次登录，避免 401 风暴下重复 wx.login）
  ensureLogin() {
    if (this._loginPromise) return this._loginPromise
    this._loginPromise = new Promise((resolve, reject) => {
      const token = wx.getStorageSync('token')
      if (token) {
        this.refreshSummary()
          .then(resolve)
          .catch(() => this.doLogin().then(resolve).catch(reject))
        return
      }
      this.doLogin().then(resolve).catch(reject)
    }).finally(() => {
      this._loginPromise = null
    })
    return this._loginPromise
  },

  doLogin() {
    if (this._doLoginPromise) return this._doLoginPromise
    this._doLoginPromise = new Promise((resolve, reject) => {
      wx.login({
        success: (res) => {
          login({ code: res.code })
            .then((data) => {
              wx.setStorageSync('token', data.token)
              this.globalData.user = data.user
              this.refreshSummary().then(resolve).catch(resolve)
            })
            .catch(reject)
        },
        fail: reject,
      })
    }).finally(() => {
      this._doLoginPromise = null
    })
    return this._doLoginPromise
  },

  refreshSummary() {
    return getSummary().then((data) => {
      this.globalData.summary = data
      if (this._summaryHandlers) {
        this._summaryHandlers.forEach((fn) => {
          try {
            fn(data)
          } catch (e) {
            /* 单个页面回调异常不影响其他 */
          }
        })
      }
      return data
    })
  },

  onSummaryUpdate(fn) {
    if (!this._summaryHandlers) this._summaryHandlers = []
    this._summaryHandlers.push(fn)
    if (this.globalData.summary) fn(this.globalData.summary)
  },

  offSummaryUpdate(fn) {
    if (!this._summaryHandlers) return
    const i = this._summaryHandlers.indexOf(fn)
    if (i >= 0) this._summaryHandlers.splice(i, 1)
  },
})
