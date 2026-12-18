import axios from 'axios'

export const api = axios.create({
  baseURL: '/api',
  timeout: 30000,
})

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('litreview_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 401 && !window.location.pathname.includes('/login')) {
      localStorage.removeItem('litreview_token')
      localStorage.removeItem('litreview_user')
      window.location.href = '/login'
    }
    return Promise.reject(err)
  },
)

export function extractError(err: unknown): string {
  if (axios.isAxiosError(err)) {
    if (err.code === 'ECONNABORTED' || err.response?.status === 408 || err.response?.status === 504) {
      const detail = err.response?.data?.detail
      return typeof detail === 'string' && detail
        ? detail
        : '请求处理超时，请稍后重试或缩小单次筛选/批处理范围'
    }
    const detail = err.response?.data?.detail
    if (typeof detail === 'string' && detail) return detail
    if (!err.response) return '网络连接异常或后端服务未响应，请检查服务状态后重试'
    return err.message || '请求失败'
  }
  return String(err)
}
