// 请求封装：token 注入 + 统一解包 + 401 自动重登录重放
const BASE_URL = 'http://127.0.0.1:8300' // 开发期本地后端；上线换 https://api.<已备案域名>

const raw = (url, method, data, retryOn401 = true) =>
  new Promise((resolve, reject) => {
    wx.request({
      url: BASE_URL + url,
      method,
      data,
      header: {
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + (wx.getStorageSync('token') || ''),
      },
      success: (res) => {
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(res.data)
          return
        }
        if (res.statusCode === 401 && retryOn401) {
          // token 过期：重新登录后重放一次
          const app = getApp()
          app
            .doLogin()
            .then(() => raw(url, method, data, false).then(resolve).catch(reject))
            .catch(reject)
          return
        }
        const detail = (res.data && res.data.detail) || `请求失败(${res.statusCode})`
        wx.showToast({ title: String(detail).slice(0, 30), icon: 'none' })
        reject(new Error(detail))
      },
      fail: (err) => {
        wx.showToast({ title: '网络异常，请稍后重试', icon: 'none' })
        reject(err)
      },
    })
  })

// ---- 认证 / 积分 ----
const login = (data) => raw('/api/v1/auth/login', 'POST', data, false)
const getMe = () => raw('/api/v1/auth/me', 'GET')
const getSummary = () => raw('/api/v1/credits/summary', 'GET')

// ---- 素材 ----
const extract = (url) => raw('/api/v1/extract', 'POST', { url })
const createManual = (data) => raw('/api/v1/materials/manual', 'POST', data)
const getMaterial = (id) => raw(`/api/v1/materials/${id}`, 'GET')

// ---- 改写 ----
const createRewrite = (data) => raw('/api/v1/rewrite', 'POST', data)
const getJob = (jobId) => raw(`/api/v1/rewrite/${jobId}`, 'GET')
const regenTitles = (jobId) => raw(`/api/v1/rewrite/${jobId}/regenerate-titles`, 'POST')
const getHistory = (page) => raw(`/api/v1/rewrite/history?page=${page || 1}`, 'GET')

// ---- 热榜 ----
const getHotboard = (tab) => raw(`/api/v1/hotboard?tab=${encodeURIComponent(tab || 'all')}`, 'GET')

// ---- 支付 ----
const getProducts = () => raw('/api/v1/products', 'GET')
const createOrder = (data) => raw('/api/v1/orders', 'POST', data)
const queryOrder = (outTradeNo) => raw(`/api/v1/orders/${outTradeNo}/query`, 'POST')
const getOrders = (status) => raw(`/api/v1/orders${status ? '?status=' + status : ''}`, 'GET')

module.exports = {
  BASE_URL,
  login, getMe, getSummary,
  extract, createManual, getMaterial,
  createRewrite, getJob, regenTitles, getHistory,
  getHotboard,
  getProducts, createOrder, queryOrder, getOrders,
}
