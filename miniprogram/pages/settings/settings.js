Page({
  data: {},

  // 协议类页面 V1 用弹窗展示（独立协议页可后续补）
  showAgreement(e) {
    const type = e.currentTarget.dataset.type
    const content = {
      user: '《用户协议》\n\n本产品为 AI 辅助创作工具，提供多平台风格改写服务。用户应对其发布的内容负责，禁止将本服务用于侵犯他人著作权等违法用途。改写生成的内容需由用户自行审核后使用。',
      privacy: '《隐私保护指引》\n\n我们仅收集为提供服务所必需的信息（微信登录标识、改写记录）。素材与改写结果留存 7 天后自动清理，审核日志依法留存。不收集与身份关联的输入内容用于其他用途。',
      ai: '《AI 生成内容使用规范》\n\n依据《人工智能生成合成内容标识办法》，本服务生成内容已添加显式标识。用户发布时应遵守平台规则，对带原创声明的内容进行改写存在侵权风险，请确保素材来源合法。',
    }[type]
    wx.showModal({
      title: '协议与规范',
      content,
      showCancel: false,
      confirmText: '我已阅读',
    })
  },

  onFeedback() {
    wx.showModal({
      title: '意见反馈',
      content: '如有问题或建议，请通过小程序「客服」功能联系我们，或发送邮件至支持邮箱。',
      showCancel: false,
      confirmText: '知道了',
    })
  },

  onAbout() {
    wx.showModal({
      title: '关于',
      content: 'AI 改写助手 V1.0\n素材进 → AI 深度改写 + 爆款标题 → 一键复制去发布',
      showCancel: false,
    })
  },
})
