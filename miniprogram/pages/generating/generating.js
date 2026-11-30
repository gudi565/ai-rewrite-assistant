const app = getApp()
const { createRewrite, getJob } = require('../../utils/api')

Page({
  data: {
    status: 'creating', // creating | polling | failed
    tip: '正在提交改写任务…',
    errorMsg: '',
    jobId: '',
  },

  onLoad(options) {
    this._params = {
      material_id: Number(options.id),
      style: options.style,
      depth: options.depth,
      tier: options.tier,
      title_count: Number(options.titleCount || 5),
    }
    this._stopped = false
    this.start()
  },

  onUnload() {
    this._stopped = true
    if (this._timer) clearTimeout(this._timer)
  },

  start() {
    createRewrite(this._params)
      .then((ack) => {
        if (this._stopped) return
        app.refreshSummary().catch(() => {})
        // 缓存命中：直接跳结果页
        if (ack.cached) {
          this.goResult(ack.job_id)
          return
        }
        this.setData({ status: 'polling', jobId: ack.job_id, tip: 'AI 改写中，通常需要 10-30 秒…' })
        this.poll(ack.job_id)
      })
      .catch((e) => {
        if (this._stopped) return
        this.setData({ status: 'failed', errorMsg: e.message || '提交失败，请重试' })
      })
  },

  poll(jobId) {
    if (this._stopped) return
    getJob(jobId)
      .then((job) => {
        if (this._stopped) return
        if (job.status === 'done') {
          app.refreshSummary().catch(() => {})
          this.goResult(jobId)
          return
        }
        if (job.status === 'failed') {
          app.refreshSummary().catch(() => {})
          this.setData({ status: 'failed', errorMsg: job.error_msg || '改写失败，已返还次数' })
          return
        }
        // pending：3 秒后继续轮询
        this._timer = setTimeout(() => this.poll(jobId), 3000)
      })
      .catch(() => {
        if (this._stopped) return
        this._timer = setTimeout(() => this.poll(jobId), 3000)
      })
  },

  goResult(jobId) {
    wx.redirectTo({ url: '/pages/result/result?jobId=' + jobId })
  },

  onRetry() {
    wx.navigateBack({ fail: () => wx.switchTab({ url: '/pages/index/index' }) })
  },
})
