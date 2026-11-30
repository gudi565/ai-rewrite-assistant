const { getMaterial, createManual } = require('../../utils/api')

Page({
  data: {
    mode: 'auto', // auto=抓取成功确认 manual=手动粘贴
    materialId: 0,
    title: '',
    content: '',
    sourcePlatform: '',
    author: '',
    publishTime: '',
    wordCount: 0,
    loading: false,
    saving: false,
  },

  onLoad(options) {
    const mode = options.mode || 'auto'
    this.setData({ mode })
    if (mode === 'auto' && options.id) {
      this.setData({ materialId: Number(options.id) })
      this.loadMaterial(Number(options.id))
    } else if (mode === 'manual') {
      // 抓取失败带过来的原始链接，便于记录来源
      if (options.url) this._sourceUrl = decodeURIComponent(options.url)
      // 热榜话题直改：预填话题标题
      if (options.topic) {
        this.setData({ title: decodeURIComponent(options.topic) })
      }
      wx.setNavigationBarTitle({ title: '手动粘贴素材' })
    }
  },

  loadMaterial(id) {
    this.setData({ loading: true })
    getMaterial(id)
      .then((m) => {
        this.setData({
          loading: false,
          title: m.title,
          content: m.content,
          sourcePlatform: m.source_platform,
          author: m.author,
          publishTime: m.publish_time,
          wordCount: m.word_count,
        })
      })
      .catch(() => this.setData({ loading: false }))
  },

  onTitleInput(e) {
    this.setData({ title: e.detail.value })
  },

  onContentInput(e) {
    this.setData({ content: e.detail.value, wordCount: e.detail.value.length })
  },

  platformName(p) {
    return { toutiao: '今日头条', wechat: '微信公众号', other: '其他' }[p] || p
  },

  // 下一步：手动模式先保存素材，再统一去改写配置
  onNext() {
    const { mode, title, content, materialId, saving } = this.data
    if (saving) return
    if (!title.trim()) {
      wx.showToast({ title: '请填写标题', icon: 'none' })
      return
    }
    if (content.trim().length < 50) {
      wx.showToast({ title: '正文至少 50 字', icon: 'none' })
      return
    }

    if (mode === 'auto') {
      // 抓取素材已落库（编辑内容用于本次改写，不回写原文库）
      wx.navigateTo({
        url: `/pages/config/config?id=${materialId}&title=${encodeURIComponent(title.trim())}`,
      })
      return
    }

    // 手动模式：先落库再跳
    this.setData({ saving: true })
    createManual({ title: title.trim(), content: content.trim(), source_url: this._sourceUrl || '' })
      .then((m) => {
        this.setData({ saving: false })
        wx.navigateTo({
          url: `/pages/config/config?id=${m.material_id}&title=${encodeURIComponent(m.title)}`,
        })
      })
      .catch(() => this.setData({ saving: false }))
  },
})
