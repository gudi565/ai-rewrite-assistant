const app = getApp()
const { getProducts, createOrder, queryOrder, getOrders } = require('../../utils/api')

Page({
  data: {
    balance: null,
    freeLeft: null,
    products: [],
    orders: [],
    buying: false,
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
    this.loadProducts()
    this.loadOrders()
  },

  loadProducts() {
    getProducts()
      .then((data) =>
        this.setData({
          products: data.list.map((p) => ({
            ...p,
            priceText: (p.price_cents / 100).toFixed(1),
            iosPriceText: (p.ios_price_cents / 100).toFixed(1),
          })),
        })
      )
      .catch(() => {})
  },

  loadOrders() {
    getOrders('paid')
      .then((data) =>
        this.setData({
          orders: data.list.map((o) => ({
            ...o,
            amountText: (o.amount_cents / 100).toFixed(2),
            packName:
              o.product_sku === 'pack_30' ? '体验包' : o.product_sku === 'pack_150' ? '标准包' : '畅写包',
          })),
        })
      )
      .catch(() => {})
  },

  // 购买：下单 → 调起虚拟支付（开发期 mock 直接对账入账）
  onBuy(e) {
    if (this.data.buying) return
    const sku = e.currentTarget.dataset.sku
    const platform = wx.getDeviceInfo ? (wx.getDeviceInfo().platform === 'ios' ? 'ios' : 'android') : 'android'
    this.setData({ buying: true })
    wx.showLoading({ title: '下单中…', mask: true })

    createOrder({ product_sku: sku, platform })
      .then((order) => {
        // 真实环境：wx.requestVirtualPayment(order.vp_params)
        // 开发 mock：直接对账入账
        if (order.vp_params && order.vp_params.mode === 'mock') {
          return queryOrder(order.out_trade_no).then((r) => {
            wx.hideLoading()
            this.setData({ buying: false })
            if (r.status === 'paid') {
              wx.showToast({ title: '已到账 ' + r.credits + ' 次', icon: 'none' })
              app.refreshSummary().catch(() => {})
              this.loadOrders()
            }
          })
        }
        // 真实虚拟支付调起（上线后启用）
        return new Promise((resolve, reject) => {
          wx.requestVirtualPayment({
            ...order.vp_params,
            success: () => {
              queryOrder(order.out_trade_no).then((r) => {
                wx.hideLoading()
                this.setData({ buying: false })
                app.refreshSummary().catch(() => {})
                this.loadOrders()
                resolve(r)
              })
            },
            fail: (err) => {
              wx.hideLoading()
              this.setData({ buying: false })
              wx.showToast({ title: '支付未完成', icon: 'none' })
              reject(err)
            },
          })
        })
      })
      .catch(() => {
        wx.hideLoading()
        this.setData({ buying: false })
      })
  },
})
