import React, { useRef, useEffect, useState } from 'react'
import * as echarts from 'echarts/core'
import { BarChart, LineChart, PieChart, TreemapChart, HeatmapChart } from 'echarts/charts'
import { TooltipComponent, GridComponent, LegendComponent, VisualMapComponent } from 'echarts/components'
import { SVGRenderer } from 'echarts/renderers'
import { useApp, useSpace, Modal, Notice } from './common'
import { fmt, compact, allFields, picUrl, describe } from './store'
import { GripHorizontal, MoreHorizontal } from 'lucide-react'

echarts.use([
  BarChart,
  LineChart,
  PieChart,
  TreemapChart,
  HeatmapChart,
  TooltipComponent,
  GridComponent,
  LegendComponent,
  VisualMapComponent,
  SVGRenderer,
])
const palette = ['#7061db', '#49ae9a', '#728fe5', '#eeb362', '#d682a4', '#87b8d3', '#a59acd', '#b4c588']

function shortLabel(text) {
  return /^\d{4}-\d{2}$/.test(text) ? text.slice(5) + '/' + text.slice(2, 4) : text
}

export function Plot({ rows, data, type, color, spark = false }) {
  const { dark } = useApp()
  const ref = useRef(null)
  useEffect(() => {
    const chart = echarts.init(ref.current, null, { renderer: 'svg' })
    const font = dark ? '#b5b8c6' : '#696d80',
      grid = dark ? '#343641' : '#eceef5',
      surface = dark ? '#1b1c22' : '#ffffff'
    const theme = { color: font, fontSize: 11, fontFamily: 'Be Vietnam Pro, sans-serif' }
    const pie = type === 'donut' || type === 'pie',
      treemap = type === 'treemap',
      heatmap = type === 'heatmap',
      matrix = !!data?.matrix,
      stacked = type === 'stacked',
      grouped = type === 'grouped',
      horizontal = type === 'bar' && !matrix,
      line = ['line', 'area'].includes(type) || spark
    const colors = [color, ...palette.filter((x) => x !== color)]
    const axis = {
      type: 'value',
      splitLine: { lineStyle: { color: grid, type: 'dashed' } },
      axisLabel: { ...theme, formatter: compact, hideOverlap: true },
    }
    const categories = {
      type: 'category',
      data: (matrix ? data.row_keys : rows.map((r) => r.label)),
      inverse: horizontal,
      axisTick: { show: false },
      axisLine: { show: false },
      boundaryGap: !line,
      axisLabel: {
        ...theme,
        margin: 12,
        hideOverlap: true,
        width: horizontal ? Math.min(158, ref.current.clientWidth * 0.33) : 76,
        overflow: 'truncate',
        formatter: shortLabel,
      },
    }
    const fill = new echarts.graphic.LinearGradient(0, 0, 0, 1, [
      { offset: 0, color: color + '50' },
      { offset: 1, color: color + '02' },
    ])
    const options = {
      animationDuration: 390,
      color: colors,
      textStyle: theme,
      tooltip: spark
        ? { show: false }
        : {
            trigger: pie || treemap || heatmap ? 'item' : 'axis',
            renderMode: 'richText',
            confine: true,
            valueFormatter: (v) => fmt(v),
            textStyle: { fontFamily: 'Be Vietnam Pro', fontSize: 12 },
            axisPointer: { type: line ? 'line' : 'shadow' },
          },
    }
    if (treemap) {
      const positive = rows.filter((r) => r.value != null && r.value > 0)
      options.series = [
        {
          type: 'treemap',
          roam: false,
          nodeClick: false,
          breadcrumb: { show: false },
          left: 2,
          right: 2,
          top: 4,
          bottom: 4,
          itemStyle: { borderColor: surface, borderWidth: 2, gapWidth: 2, borderRadius: 5 },
          label: {
            show: true,
            fontFamily: 'Be Vietnam Pro',
            fontSize: 11,
            color: '#fff',
            formatter: (p) => `${p.name}\n${compact(p.value)}`,
          },
          data: positive.map((r, i) => ({
            name: r.label,
            value: r.value,
            itemStyle: { color: colors[i % colors.length] },
          })),
        },
      ]
    } else if (heatmap && matrix) {
      const colKeys = data.column_keys || []
      const rowKeys = data.row_keys || []
      const lookup = new Map(rows.map((r) => [r.label + '\0' + r.series, r.value]))
      const points = []
      const vals = []
      rowKeys.forEach((rk, y) => {
        colKeys.forEach((ck, x) => {
          const v = lookup.get(rk + '\0' + ck)
          if (v != null) vals.push(v)
          points.push([x, y, v ?? null])
        })
      })
      const minV = vals.length ? Math.min(...vals) : 0
      const maxV = vals.length ? Math.max(...vals) : 1
      options.tooltip = {
        ...options.tooltip,
        formatter: (p) => {
          const [x, y, v] = p.value
          return `${rowKeys[y]} × ${colKeys[x]}<br/><b>${fmt(v)}</b> ${data.unit || ''}`
        },
      }
      options.grid = { left: 6, right: 12, top: 8, bottom: 38, containLabel: true }
      options.xAxis = {
        type: 'category',
        data: colKeys,
        axisTick: { show: false },
        axisLine: { show: false },
        axisLabel: { ...theme, width: 72, overflow: 'truncate', formatter: shortLabel },
      }
      options.yAxis = {
        type: 'category',
        data: rowKeys,
        inverse: true,
        axisTick: { show: false },
        axisLine: { show: false },
        axisLabel: { ...theme, width: 115, overflow: 'truncate', formatter: shortLabel },
      }
      options.visualMap = {
        min: minV,
        max: maxV === minV ? minV + 1 : maxV,
        orient: 'horizontal',
        left: 'center',
        bottom: 2,
        itemWidth: 10,
        itemHeight: 110,
        textStyle: theme,
        formatter: compact,
        inRange: {
          color: dark
            ? ['#232533', '#3b3472', '#6454c7', '#9b8aff']
            : ['#eef0fb', '#c7c1f5', '#8c7ee6', '#5645c6'],
        },
      }
      options.series = [
        {
          type: 'heatmap',
          data: points,
          itemStyle: { borderColor: surface, borderWidth: 2, borderRadius: 4 },
          label: {
            show: rowKeys.length * colKeys.length <= 72,
            fontFamily: 'Be Vietnam Pro',
            fontSize: 10,
            color: dark ? '#f2f2f7' : '#1f202b',
            formatter: (p) => (p.value[2] == null ? '' : compact(p.value[2])),
          },
        },
      ]
    } else if (pie) {
      options.legend = {
        type: 'scroll',
        orient: 'vertical',
        left: '51%',
        top: 'center',
        height: '80%',
        textStyle: { ...theme, width: 110, overflow: 'truncate' },
        icon: 'circle',
        itemHeight: 9,
        itemWidth: 9,
      }
      options.series = [
        {
          type: 'pie',
          center: ['25%', '50%'],
          radius: type === 'pie' ? ['0%', '72%'] : ['46%', '72%'],
          padAngle: type === 'pie' ? 0.6 : 1.4,
          label: { show: false },
          itemStyle: { borderRadius: type === 'pie' ? 3 : 4, borderColor: surface, borderWidth: type === 'pie' ? 1.5 : 0 },
          data: rows.map((r) => ({ name: r.label, value: r.value })),
        },
      ]
    } else if (matrix && (stacked || grouped || line || type === 'column' || type === 'bar')) {
      const colKeys = data.column_keys || []
      const rowKeys = data.row_keys || []
      const lookup = new Map(rows.map((r) => [r.label + '\0' + r.series, r.value]))
      options.legend = {
        type: 'scroll',
        top: 0,
        textStyle: { ...theme, width: 95, overflow: 'truncate' },
        icon: 'circle',
        itemHeight: 8,
        itemWidth: 8,
      }
      options.grid = { left: 4, right: 14, top: 32, bottom: 6, containLabel: true }
      options.xAxis = categories
      options.yAxis = axis
      options.series = colKeys.map((ck, idx) => ({
        name: ck,
        type: line ? 'line' : 'bar',
        stack: stacked ? 'total' : undefined,
        smooth: line ? 0.22 : undefined,
        barMaxWidth: stacked ? 42 : 24,
        showSymbol: rowKeys.length === 1,
        lineStyle: line ? { width: 2.2 } : undefined,
        itemStyle: {
          color: colors[idx % colors.length],
          borderRadius: stacked ? (idx === colKeys.length - 1 ? [4, 4, 0, 0] : [0, 0, 0, 0]) : [4, 4, 0, 0],
        },
        data: rowKeys.map((rk) => lookup.get(rk + '\0' + ck) ?? null),
      }))
    } else {
      options.grid = spark
        ? { top: 3, left: 1, right: 1, bottom: 1 }
        : { left: 4, right: horizontal ? 12 : 20, top: 14, bottom: 6, containLabel: true }
      options.xAxis = spark
        ? { type: 'category', show: false, boundaryGap: false, data: categories.data }
        : horizontal
          ? axis
          : categories
      options.yAxis = spark
        ? { type: 'value', show: false, scale: true }
        : horizontal
          ? categories
          : axis
      options.series = [
        {
          type: line ? 'line' : 'bar',
          smooth: 0.22,
          barMaxWidth: horizontal ? 19 : 48,
          showSymbol: rows.length === 1,
          symbolSize: 7,
          lineStyle: { color, width: spark ? 1.7 : 2.6 },
          itemStyle: { color, borderRadius: horizontal ? [0, 5, 5, 0] : [5, 5, 0, 0] },
          areaStyle: type === 'area' || spark ? { color: fill } : undefined,
          data: rows.map((r) => r.value),
        },
      ]
    }
    chart.setOption(options)
    const observer = new ResizeObserver(() => chart.resize())
    observer.observe(ref.current)
    return () => {
      observer.disconnect()
      chart.dispose()
    }
  }, [rows, data, type, color, dark, spark])
  return <div ref={ref} className={spark ? 'spark' : 'plot'} />
}

function saveCsv(data) {
  const escape = (v) => {
    let val = String(v ?? '')
    if (typeof v === 'string' && /^[=+@\-\t\r]/.test(val)) val = "'" + val
    return '"' + val.replaceAll('"', '""') + '"'
  }
  let lines
  if (data.matrix) {
    const lookup = new Map(data.rows.map((r) => [r.label + '\0' + r.series, r.value]))
    const cols = data.column_keys || []
    const rkeys = data.row_keys || []
    lines = [
      [`${data.dimension} \\ ${data.dimension2}`, ...cols, 'Tổng'],
      ...rkeys.map((rk) => [
        rk,
        ...cols.map((ck) => lookup.get(rk + '\0' + ck) ?? ''),
        data.row_totals?.[rk] ?? '',
      ]),
      ['Tổng chung', ...cols.map((ck) => data.column_totals?.[ck] ?? ''), data.grand_total ?? ''],
    ]
  } else {
    lines = [[data.dimension || 'Nhóm', data.metric], ...data.rows.map((r) => [r.label, r.value])]
  }
  const blob = new Blob(['\uFEFF' + lines.map((row) => row.map(escape).join(',')).join('\r\n')], {
    type: 'text/csv;charset=utf-8',
  })
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = 'Forma - ' + data.metric + '.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
function PivotTable({ data }) {
  const cols = data.column_keys || []
  const rkeys = data.row_keys || []
  const lookup = new Map(data.rows.map((r) => [r.label + '\0' + r.series, r.value]))
  return (
    <div className="scroll pivotWrap">
      <table className="pivotTable">
        <thead>
          <tr>
            <th>
              {data.dimension} \ {data.dimension2}
            </th>
            {cols.map((ck) => (
              <th key={ck}>{shortLabel(ck)}</th>
            ))}
            <th className="pivotTotal">Tổng</th>
          </tr>
        </thead>
        <tbody>
          {rkeys.map((rk) => (
            <tr key={rk}>
              <td>
                <b>{shortLabel(rk)}</b>
              </td>
              {cols.map((ck) => {
                const v = lookup.get(rk + '\0' + ck)
                return <td key={ck}>{v == null ? '—' : fmt(v)}</td>
              })}
              <td className="pivotTotal">{fmt(data.row_totals?.[rk])}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th>Tổng chung</th>
            {cols.map((ck) => (
              <th key={ck}>{fmt(data.column_totals?.[ck])}</th>
            ))}
            <th className="pivotTotal">{fmt(data.grand_total)}</th>
          </tr>
        </tfoot>
      </table>
    </div>
  )
}
function ResultTable({ data }) {
  if (data.matrix) return <PivotTable data={data} />
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>{data.dimension || 'Chỉ số'}</th>
            <th>
              {data.metric} {data.unit && '(' + data.unit + ')'}
            </th>
          </tr>
        </thead>
        <tbody>
          {data.rows.map((r, i) => (
            <tr key={i}>
              <td>{data.dimension ? r.label : 'Tổng hợp'}</td>
              <td>{fmt(r.value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Inspector({ data, title, close }) {
  const ws = useSpace()
  const { inform } = useApp()
  const fields = Object.entries(data.fields).filter(([key]) =>
    new RegExp(key.replace('.', '\\.') + '\\b').test(data.sql)
  )
  return (
    <Modal title={title} close={close} wide>
      <div className="stack">
        <p>{data.definition || data.metric}</p>
        {data.quality_notes?.length > 0 && (
          <div className="notes stack smallgap">
            {data.quality_notes.map((n, i) => (
              <p key={i}>{n}</p>
            ))}
          </div>
        )}
        <div className="split">
          <h3>Kết quả · {data.rows.length} dòng</h3>
          <button onClick={() => saveCsv(data)}>Xuất CSV</button>
        </div>
        <div className="limited">
          <ResultTable data={data} />
        </div>
        <div className="split">
          <h3>SQL đã chạy</h3>
          <button
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(data.sql)
                inform('Đã sao chép SQL')
              } catch {
                inform('Hãy chọn SQL để sao chép.')
              }
            }}
          >
            Sao chép SQL
          </button>
        </div>
        <pre>{data.sql}</pre>
        <p>Tham số theo thứ tự: {JSON.stringify(data.parameters)}</p>
        <div className="chips">
          {fields.map(([k, v]) => (
            <span key={k}>
              {k} · {ws.tables.find((t) => t.id === k.split('.')[0])?.name}.{v}
            </span>
          ))}
        </div>
      </div>
    </Modal>
  )
}

function useData(q) {
  const { request } = useApp(),
    ws = useSpace()
  const [state, set] = useState({})
  const signature = JSON.stringify([q, ws.links, ws.metrics.find((m) => m.id === q?.metric)])
  useEffect(() => {
    let live = true
    if (q) {
      set({})
      request('/query', q)
        .then((data) => {
          if (live) set({ data })
        })
        .catch((e) => {
          if (live) set({ error: e.message })
        })
    } else set({})
    return () => {
      live = false
    }
  }, [signature, request])
  return state
}

function Insight({ data, query }) {
  const rows = data.rows.filter((r) => r.value !== null)
  if (!rows.length) return null
  const ascending = !data.temporal && query.sort === 'asc'
  const best = rows.reduce((a, b) => ((ascending ? a.value < b.value : a.value > b.value) ? a : b))
  const kind = rows.length === 1 ? 'Kết quả' : ascending ? 'Thấp nhất' : 'Cao nhất'
  const label = best.series ? `${best.label} × ${best.series}` : best.label
  return (
    <p className="highlight" title={label}>
      {kind} · <b>{label}</b> · {fmt(best.value)} {data.unit}
    </p>
  )
}

export function ChartCard({
  widget: w,
  filters = [],
  editing = false,
  onEdit,
  onRemove,
  onDuplicate,
  insight = false,
}) {
  const ws = useSpace()
  const [inspect, setInspect] = useState(false),
    [menu, setMenu] = useState(false)
  const q = w.query ? { ...w.query, filters: [...(w.query.filters || []), ...filters] } : null
  const { data, error } = useData(q)
  const kpi = q?.chart === 'kpi'
  const field = ws.metrics.find((m) => m.id === q?.metric)?.field || q?.metric
  const dates = allFields(ws).filter((c) => c.kind === 'date')
  const tid = field?.split('.')[0]
  const config = ws.tables.find((t) => t.id === tid)?.profile
  const linked = ws.links.filter((l) => l.many.split('.')[0] === tid).map((l) => l.one.split('.')[0])
  const date = config
    ? dates.find((c) => c.id === config.time)
    : dates.find((c) => c.id.split('.')[0] === tid) ||
      dates.find((c) => linked.includes(c.id.split('.')[0]))
  const trend = useData(
    kpi && date ? { ...q, dimension: date.id, period: config?.period || 'month', chart: 'line' } : null
  ).data
  const title = w.title || (q ? describe(ws, q) : '')
  const hasData = data?.rows.some((r) => r.value != null)
  const tools = (
    <div className="cardTools">
      {editing && (
        <button className="icon drag" title="Kéo để di chuyển">
          <GripHorizontal size={17} />
        </button>
      )}
      {(q || editing) && (
        <button className="icon" onClick={() => setMenu(!menu)} title="Tùy chọn">
          <MoreHorizontal size={18} />
        </button>
      )}
      {menu && (
        <>
          <div className="menumask" onClick={() => setMenu(false)} />
          <div className="popup" onClick={() => setMenu(false)}>
            {editing && <button onClick={onEdit}>Chỉnh sửa</button>}
            {data && (
              <>
                <button onClick={() => setInspect(true)}>Dữ liệu & SQL</button>
                <button onClick={() => saveCsv(data)}>Xuất CSV</button>
              </>
            )}
            {editing && (
              <>
                <button onClick={onDuplicate}>Nhân đôi</button>
                <button className="danger" onClick={onRemove}>
                  Bỏ khỏi trang
                </button>
              </>
            )}
            {!data && !editing && <p>Chưa có kết quả</p>}
          </div>
        </>
      )}
    </div>
  )
  if (w.kind === 'image')
    return (
      <article className="box widget imagecard">
        <img src={picUrl(w.image)} alt={w.title} draggable={false} />
        {tools}
      </article>
    )
  return (
    <article className={'box widget ' + (kpi ? 'kpi ' : '') + (menu ? 'over' : '')}>
      <div className="split cardHead">
        <h3 className={editing ? 'drag' : ''} title={title}>
          {kpi && <i style={{ background: w.color }} />}
          {title}
        </h3>
        {tools}
      </div>
      {insight && !kpi && hasData && <Insight data={data} query={q} />}
      {w.kind === 'text' ? (
        <div className="textwidget" style={{ color: w.color }}>
          {w.text}
        </div>
      ) : error ? (
        <Notice error={error} />
      ) : !data ? (
        <div className="skeleton" />
      ) : !hasData ? (
        <p className="center">Không có dữ liệu</p>
      ) : kpi ? (
        <>
          <div className="value" title={fmt(data.rows[0].value) + ' ' + data.unit}>
            {fmt(data.rows[0].value)} <small>{data.unit}</small>
          </div>
          <div className="kpiFoot">
            {trend && trend.rows.length > 1 ? (
              <>
                <span>
                  Theo{' '}
                  {{ day: 'ngày', week: 'tuần', quarter: 'quý', year: 'năm' }[config?.period] ||
                    'tháng'}
                </span>
                <Plot rows={trend.rows} type="area" color={w.color} spark />
              </>
            ) : (
              <span>{data.metric}</span>
            )}
          </div>
        </>
      ) : q.chart === 'table' || q.chart === 'pivot' ? (
        <ResultTable data={data} />
      ) : ['donut', 'pie', 'treemap'].includes(q.chart) &&
        (data.rows.some((r) => r.value < 0) || data.rows.every((r) => !r.value)) ? (
        <ResultTable data={data} />
      ) : (
        <Plot rows={data.rows} data={data} color={w.color} type={q.chart} />
      )}
      {data?.quality_notes?.length > 0 && !kpi && (
        <p className="cardQuality" title={data.quality_notes.join(' · ')}>
          Lưu ý dữ liệu: {data.quality_notes[0]}
        </p>
      )}
      {inspect && data && <Inspector data={data} title={title} close={() => setInspect(false)} />}
    </article>
  )
}
