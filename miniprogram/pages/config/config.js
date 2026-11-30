const app = getApp()

Page({
  data: {
    materialId: 0,
    materialTitle: '',
    style: 'toutiao',
    depth: 'deep',
    tier: 'standard',
    titleCount: 5,
    costPreview: 1,
    balance: null,
    submitting: false,
    styles: [
      { key: 'toutiao', name: '今日头条', desc: '口语化、段落短、标题有冲击力' },
      { key: 'gzh', name: '公众号', desc: '有质感、逻辑层次、不标题党' },
      { key: 'xhs', name: '小红书', desc: '种草感、第一人称、带话题标签' },
    ],
    depths: [
      { key: 'light', name: '轻度润色', desc: '保留结构，优化表达' },
      { key: 'deep', name: '深度重构', desc: '重组结构，原创度更高' },
    ],
    tiers: [
      { key: 'standard', name: '标准', cost: 1, desc: '快速成稿' },
      { key: 'pro', name: '精品', cost: 2, desc: '更接近真人手写' },
    ],
  },

  onLoad(options) {
    this.setData({
      materialId: Number(options.id),
      materialTitle: decodeURIComponent(options.title || ''),
    })
    this._onSummary = (s) => this.setData({ balance: s.balance })
    app.onSummaryUpdate(this._onSummary)
    this.updateCost()
  },

  onUnload() {
    app.offSummaryUpdate(this._onSummary)
  },

  onShow() {
    app.ensureLogin().catch(() => {})
  },

  pick(e) {
    const { field, value } = e.currentTarget.dataset
    this.setData({ [field]: value }, () => this.updateCost())
  },

  updateCost() {
    const cost = this.data.tier === 'pro' ? 2 : 1
    this.setData({ costPreview: cost })
  },

  onSubmit() {
    if (this.data.submitting) return
    const { materialId, style, depth, tier, titleCount, balance, costPreview } = this.data
    if (balance !== null && balance < costPreview) {
      wx.showModal({
        title: '次数不足',
        content: '本次改写需要 ' + costPreview + ' 次，当前余额不足，请先购买次数包',
        confirmText: '去购买',
        success: (r) => {
          if (r.confirm) wx.navigateTo({ url: '/pages/credits/credits' })
        },
      })
      return
    }
    this.setData({ submitting: true })
    wx.navigateTo({
      url: `/pages/generating/generating?id=${materialId}&style=${style}&depth=${depth}&tier=${tier}&titleCount=${titleCount}`,
    })
    // 提交状态由生成中页接管，返回时重置
    setTimeout(() => this.setData({ submitting: false }), 500)
  },
})
