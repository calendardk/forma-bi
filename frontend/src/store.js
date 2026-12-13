import { configureStore, createSlice } from '@reduxjs/toolkit'

const slice = createSlice({
  name: 'workspace',
  initialState: {
    spaces: [],
    current: null,
    status: { providers: {}, db: {} },
    theme: localStorage.theme || 'auto',
    provider: 'local',
  },
  reducers: {
    loaded(state, { payload }) {
      state.current = payload
      const summary = { ...payload, tables: payload.tables.length, boards: payload.boards.length }
      const { name, id, cover, tables, boards } = summary
      const meta = { name, id, cover, tables, boards }
      const index = state.spaces.findIndex((s) => s.id === id)
      if (index === -1) state.spaces.push(meta)
      else state.spaces[index] = meta
    },
    listed(state, { payload }) {
      state.spaces = payload
    },
    status(state, { payload }) {
      state.status = payload
    },
    theme(state, { payload }) {
      state.theme = payload
    },
    provider(state, { payload }) {
      state.provider = payload
    },
  },
})
export const actions = slice.actions
export const store = configureStore({ reducer: slice.reducer })

// Keep partially received events until the blank line that ends the message.
export async function askStream(id, question, onProgress) {
  const res = await fetch('/api/spaces/' + id + '/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(question),
  })
  if (!res.ok) throw Error((await res.json()).detail)
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    const events = (buffer + value).split('\n\n')
    buffer = events.pop()
    for (const raw of events) {
      if (!raw.startsWith('data: ')) continue
      const event = JSON.parse(raw.slice(6))
      if (event.detail) throw Error(event.detail)
      if (event.progress) onProgress(event.progress)
      if (event.workspace) {
        if (store.getState().current.id === id) store.dispatch(actions.loaded(event.workspace))
        return
      }
    }
  }
  throw Error('Mất kết nối trước khi nhận đủ kết quả.')
}

export async function api(path, body, method) {
  const multi = body instanceof FormData
  const response = await fetch('/api' + path, {
    method: method || (body ? 'POST' : 'GET'),
    headers: body && !multi ? { 'Content-Type': 'application/json' } : {},
    body: multi ? body : JSON.stringify(body),
  })
  const data = await response.json().catch(() => ({ detail: 'Không đọc được phản hồi từ máy chủ.' }))
  if (!response.ok) throw new Error(data.detail || 'Không thể thực hiện yêu cầu.')
  return data
}
export const uid = () => crypto.randomUUID().slice(0, 12)
export const covers = [
  'olist',
  'marketing',
  'people',
  'retail',
  'finance',
  'logistics',
  'factory',
  'education',
  'energy',
  'hospitality',
  'agriculture',
  'digital',
]
export const coverNames = [
  'Thương mại điện tử',
  'Marketing',
  'Nhân sự',
  'Bán lẻ',
  'Tài chính',
  'Vận tải',
  'Sản xuất',
  'Giáo dục',
  'Năng lượng',
  'Lưu trú',
  'Nông nghiệp',
  'Sản phẩm số',
]
export const coverImg = (key) => '/images/cover-' + key + '.webp'
export const picUrl = (name) => (name.startsWith('user-') ? '/media/' : '/images/') + name
export const allFields = (ws) =>
  ws.tables.flatMap((t) => t.columns.map((c) => ({ ...c, table: t.name })))
export const fmt = (v, digits = 2) =>
  v == null ? '—' : Number(v).toLocaleString('vi-VN', { maximumFractionDigits: digits })
export const compact = (v) =>
  Math.abs(v) >= 1e6 ? fmt(v / 1e6, 1) + ' tr' : Math.abs(v) >= 1000 ? fmt(v / 1000, 1) + ' N' : fmt(v)
export const opNames = {
  count: 'Đếm dòng',
  distinct: 'Đếm duy nhất',
  sum: 'Tổng',
  avg: 'Trung bình',
  min: 'Nhỏ nhất',
  max: 'Lớn nhất',
  product: 'Tổng tích hai cột',
  ratio: 'Tổng A / Tổng B',
  per_distinct: 'Tổng A / Số giá trị B duy nhất',
  match: 'Đếm dòng khớp',
  share: 'Tỷ lệ dòng khớp (%)',
  percent: 'Tỷ lệ cột 0/1 (%)',
  low: 'Tỷ lệ điểm ≤ 2 (%)',
}
export const kinds = { category: 'Phân loại', number: 'Số', date: 'Thời gian' }
export const chartNames = {
  kpi: 'Thẻ KPI',
  line: 'Đường',
  area: 'Miền',
  column: 'Cột',
  bar: 'Thanh ngang',
  donut: 'Vòng',
  pie: 'Tròn',
  treemap: 'Treemap (Tỷ trọng)',
  stacked: 'Cột chồng (2 chiều)',
  grouped: 'Cột nhóm (2 chiều)',
  heatmap: 'Bản đồ nhiệt (2 chiều)',
  pivot: 'Bảng chéo Pivot (2 chiều)',
  table: 'Bảng',
}
export const colors = ['#7061db', '#279f86', '#5281dc', '#d98a45', '#cc577e', '#45aabb']
export const freshBoard = () => ({
  id: '',
  title: 'Dashboard mới',
  background: '',
  filters: [],
  widgets: [],
})

export function chartCard(query, title, idx = 0) {
  const kpi = query.chart === 'kpi'
  return {
    id: uid(),
    kind: 'chart',
    title,
    query,
    color: colors[idx % colors.length],
    w: kpi ? 3 : 6,
    h: kpi ? 3 : 7,
    x: 0,
    y: 0,
  }
}
export function appendWidget(board, widget) {
  const y = Math.max(0, ...board.widgets.map((w) => w.y + w.h))
  const last = board.widgets.at(-1)
  const fits = last && last.x + last.w + widget.w <= 12 && last.h === widget.h && last.y + last.h === y
  return {
    ...board,
    widgets: [...board.widgets, { ...widget, x: fits ? last.x + last.w : 0, y: fits ? last.y : y }],
  }
}
export function describe(ws, q) {
  const columns = allFields(ws)
  const col = columns.find((c) => c.id === q.metric)
  const metric =
    ws.metrics.find((m) => m.id === q.metric)?.title ||
    (q.op === 'count' ? 'Số dòng' : (opNames[q.op] || '') + ' ' + (col?.name || ''))
  const dim = columns.find((c) => c.id === q.dimension)
  const dim2 = columns.find((c) => c.id === q.dimension2)
  const d1 = dim
    ? dim.kind === 'date'
      ? { day: 'ngày', month: 'tháng', quarter: 'quý', year: 'năm' }[q.period] || 'tháng'
      : dim.name
    : ''
  const d2 = dim2
    ? dim2.kind === 'date'
      ? { day: 'ngày', month: 'tháng', quarter: 'quý', year: 'năm' }[q.period] || 'tháng'
      : dim2.name
    : ''
  return metric + (d1 ? ' theo ' + d1 + (d2 ? ' × ' + d2 : '') : '')
}
