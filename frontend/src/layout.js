// The first release stored 12 columns with 16px gutters and a 35px row.
// Only the persistence format uses these units. React Grid Layout now operates in CSS pixels.
const gap = 16
const rowStep = 51
const bound = (v, min, max) => Math.min(max, Math.max(min, Math.round(v)))
export function pixelLayout(widgets, width, mobile = false) {
  const step = (width + gap) / 12
  const order = mobile ? [...widgets].sort((a, b) => a.y - b.y || a.x - b.x) : widgets
  let top = 0
  return order.map((item) => {
    const kpi = item.query?.chart === 'kpi'
    const minW = item.kind === 'chart' ? (kpi ? 116 : 160) : 64
    const minH = item.kind === 'chart' ? (kpi ? 104 : 142) : 48
    const x = mobile ? 0 : Math.min(width - 1, Math.round(item.x * step))
    const w = mobile ? width : Math.max(1, Math.round((item.x + item.w) * step) - gap - x)
    const h = Math.round(item.h * rowStep) - gap
    const y = mobile ? top : Math.round(item.y * rowStep)
    top = y + h + gap
    return { i: item.id, x, y, w, h, minW: Math.min(w, minW), minH: Math.min(h, minH), maxH: 3044 }
  })
}

export function fitRect(rect, width, patch) {
  const next = { ...rect, ...patch }
  const w = bound(next.w, rect.minW, width)
  const h = bound(next.h, rect.minH, rect.maxH)
  return { ...rect, x: bound(next.x, 0, width - w), y: bound(next.y, 0, 255000), w, h }
}

export function saveRect(widget, rect, width) {
  const step = (width + gap) / 12
  return {
    ...widget,
    x: rect.x / step,
    y: rect.y / rowStep,
    w: (rect.w + gap) / step,
    h: (rect.h + gap) / rowStep,
  }
}
