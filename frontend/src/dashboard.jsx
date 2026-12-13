import React, { useState, useEffect, useRef } from 'react'
import { useNavigate, useParams, useLocation } from 'react-router-dom'
import GridLayout from 'react-grid-layout'
import { pixelLayout, fitRect, saveRect } from './layout'
import { Plus, SlidersHorizontal, Check } from 'lucide-react'
import {
  useSpace,
  useApp,
  Field,
  Select,
  AskInput,
  PanelTitle,
  Blank,
  Modal,
  ColumnSelect,
  FilterList,
  Notice,
} from './common'
import {
  uid,
  covers,
  allFields,
  opNames,
  chartNames,
  appendWidget,
  chartCard,
  describe,
  freshBoard,
  picUrl,
  coverImg,
} from './store'
import { ChartCard } from './charts'

function Canvas({ board, edit, change, onEdit }) {
  const wrap = useRef(null)
  const [width, setWidth] = useState(0)
  const { dark } = useApp()
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)))
    observer.observe(wrap.current)
    return () => observer.disconnect()
  }, [])
  const mobile = width < 740
  const [selected, select] = useState('')
  const [live, setLive] = useState(null)
  const layout = pixelLayout(board.widgets, width, mobile)
  const active = layout.find((r) => r.i === selected) || layout[0]
  const showTools = edit && !mobile && active
  function adjust(rect, patch) {
    if (!edit || mobile || !rect) return
    const next = fitRect(rect, width, patch)
    if (['x', 'y', 'w', 'h'].every((k) => rect[k] === next[k])) return
    change({
      ...board,
      widgets: board.widgets.map((item) => (item.id === rect.i ? saveRect(item, next, width) : item)),
    })
  }
  function track(_, old, item) {
    select(item.i)
    setLive({ ...item })
  }
  function finish(_, old, item) {
    setLive(null)
    adjust(
      layout.find((r) => r.i === item.i),
      item
    )
  }
  function layer(front) {
    const others = board.widgets.filter((w) => w.id !== active.i)
    const current = board.widgets.find((w) => w.id === active.i)
    change({ ...board, widgets: front ? [...others, current] : [current, ...others] })
  }
  const bg = board.background
    ? 'url(/images/bg-' + board.background + '-' + (dark ? 'dark' : 'light') + '.webp)'
    : ''
  return (
    <>
      {showTools && (
        <div className="positionTools row box">
          <select
            aria-label="Thành phần đang chỉnh"
            value={active.i}
            onChange={(e) => select(e.target.value)}
          >
            {board.widgets.map((item, i) => (
              <option key={item.id} value={item.id}>
                {i + 1}. {item.title || { image: 'Ảnh', text: 'Văn bản', chart: 'Biểu đồ' }[item.kind]}
              </option>
            ))}
          </select>
          {Object.entries({ x: 'X', y: 'Y', w: 'Rộng', h: 'Cao' }).map(([field, name]) => {
            const current = (live || active)[field]
            return (
              <label key={active.i + field + current} className="row">
                {name}
                <input
                  type="number"
                  aria-label={name + ' (px)'}
                  defaultValue={current}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') e.currentTarget.blur()
                    if (e.key === 'Escape') {
                      e.currentTarget.value = current
                      e.currentTarget.blur()
                    }
                  }}
                  onBlur={(e) => {
                    const value = e.target.valueAsNumber
                    e.target.value = active[field]
                    if (Number.isFinite(value)) adjust(active, { [field]: value })
                  }}
                />
              </label>
            )
          })}
          <small>px</small>
          <div className="row layers">
            <button onClick={() => layer(false)} disabled={active.i === board.widgets[0].id}>
              Ra sau
            </button>
            <button onClick={() => layer(true)} disabled={active.i === board.widgets.at(-1).id}>
              Lên trước
            </button>
          </div>
        </div>
      )}
      {edit && width > 0 && mobile && (
        <small>Mở rộng cửa sổ để chỉnh vị trí và kích thước theo pixel.</small>
      )}
      <div
        ref={wrap}
        className={'canvas ' + (edit ? 'editing ' : '') + (bg ? 'hasbg' : '')}
        style={{ backgroundImage: bg }}
      >
        {width > 0 && (
          <GridLayout
            width={width}
            layout={layout}
            cols={width}
            rowHeight={1}
            margin={[0, 0]}
            compactType={null}
            allowOverlap
            resizeHandles={['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw']}
            onDragStart={track}
            onResizeStart={track}
            onDrag={track}
            onResize={track}
            onDragStop={finish}
            onResizeStop={finish}
            containerPadding={[0, 0]}
            isDraggable={!!edit && !mobile}
            isResizable={!!edit && !mobile}
            draggableHandle=".drag"
          >
            {board.widgets.map((w) => (
              <div
                key={w.id}
                className={showTools && active.i === w.id ? 'currentItem' : ''}
                onPointerDownCapture={() => {
                  if (edit) select(w.id)
                }}
              >
                <ChartCard
                  widget={w}
                  filters={board.filters}
                  editing={edit}
                  onEdit={() => onEdit(w)}
                  onDuplicate={() => change(appendWidget(board, { ...w, id: uid() }))}
                  onRemove={() =>
                    change({ ...board, widgets: board.widgets.filter((c) => c.id !== w.id) })
                  }
                />
              </div>
            ))}
          </GridLayout>
        )}
      </div>
    </>
  )
}

function Filters({ value, apply }) {
  const [draft, set] = useState(null)
  return (
    <>
      <button onClick={() => set(value)}>
        <SlidersHorizontal size={15} /> Bộ lọc{value.length ? ' (' + value.length + ')' : ''}
      </button>
      {draft && (
        <Modal title="Lọc toàn bộ dashboard" close={() => set(null)} wide>
          <div className="stack">
            <p>Các điều kiện được kết hợp bằng AND. Các bảng khác nhau cần có liên kết.</p>
            <FilterList filters={draft} onChange={set} />
            <div className="split">
              <button onClick={() => set([])}>Xóa điều kiện</button>
              <button
                disabled={draft.some(
                  (f) => !f.field || (!['is_null', 'not_null'].includes(f.op) && f.value === '')
                )}
                className="primary"
                onClick={() => {
                  apply(draft)
                  set(null)
                }}
              >
                Áp dụng
              </button>
            </div>
          </div>
        </Modal>
      )}
    </>
  )
}

export function Overview() {
  const ws = useSpace(),
    nav = useNavigate(),
    { newBoard, dark } = useApp()
  const [id, setId] = useState(localStorage['board_' + ws.id] || '')
  const [filter, setFilter] = useState(null)
  const board = ws.boards.find((b) => b.id === id) || ws.boards[0]
  const table = ws.tables[0]
  const current = board && { ...board, filters: filter ?? board.filters }
  const example =
    ws.id === 'olist'
      ? 'Ví dụ, top 5 nhóm hàng theo GMV'
      : ws.id === 'marketing'
        ? 'Ví dụ, chi phí theo kênh'
        : 'Ví dụ, tạo dashboard tổng quan'
  return (
    <>
      <section className="hero">
        <img src={'/images/hero-' + (dark ? 'dark' : 'light') + '.webp'} alt="" />
        <div className="heroBody">
          <span className="eyebrow">
            {ws.id === 'marketing'
              ? 'DỮ LIỆU MÔ PHỎNG'
              : ws.id === 'olist'
                ? 'DỮ LIỆU MẪU  /  OLIST'
                : 'WORKSPACE'}{' '}
            · {ws.tables.length} BẢNG · {ws.metrics.length} CHỈ SỐ
          </span>
          <h1>{ws.name}</h1>
          <AskInput onSend={(text) => nav('/chat', { state: { text } })} placeholder={example} />
        </div>
      </section>
      {board ? (
        <>
          <div className="split boardTitle">
            <div className="row">
              {ws.boards.length === 1 ? (
                <h2>{board.title}</h2>
              ) : (
                <Select
                  className="titleSelect"
                  aria-label="Chọn dashboard"
                  value={board.id}
                  onChange={(id) => {
                    setId(id)
                    localStorage['board_' + ws.id] = id
                    setFilter(null)
                  }}
                  choices={Object.fromEntries(ws.boards.map((b) => [b.id, b.title]))}
                />
              )}
            </div>
            <div className="row">
              <Filters value={current.filters} apply={setFilter} />
              <button onClick={() => nav('/edit/' + board.id, { state: { board: current } })}>
                Chỉnh sửa
              </button>
            </div>
          </div>
          <Canvas board={current} />
        </>
      ) : (
        <Blank
          title={table ? 'Tạo dashboard đầu tiên' : 'Thêm dữ liệu đầu tiên'}
          desc={
            table
              ? 'Tự chọn biểu đồ hoặc để trợ lý gợi ý theo bảng đã nhập.'
              : 'Nhập file hoặc kết nối một cơ sở dữ liệu để bắt đầu.'
          }
        >
          <button
            className="primary"
            onClick={table ? newBoard : () => nav('/data', { state: { upload: true } })}
          >
            {table ? 'Tạo dashboard' : 'Nhập dữ liệu'}
          </button>
          {table && (
            <button onClick={() => nav('/chat', { state: { text: 'Tạo dashboard tổng quan' } })}>
              Gợi ý từ trợ lý
            </button>
          )}
        </Blank>
      )}
    </>
  )
}

export function Boards() {
  const ws = useSpace(),
    nav = useNavigate(),
    { newBoard, update, inform } = useApp()
  function open(b) {
    localStorage['board_' + ws.id] = b.id
    nav('/')
  }
  async function remove(b) {
    if (!confirm('Xóa dashboard “' + b.title + '” khỏi workspace?')) return
    try {
      await update('/boards/' + b.id, undefined, 'DELETE')
    } catch (e) {
      inform(e.message)
    }
  }
  return (
    <>
      <PanelTitle title="Dashboard" desc={ws.boards.length + ' báo cáo trong ' + ws.name} />
      <div className="cards">
        {ws.boards.map((b) => (
          <div key={b.id} className="box boardItem">
            <button className="thumb" onClick={() => open(b)}>
              <img
                src={
                  b.widgets.find((w) => w.kind === 'image')
                    ? picUrl(b.widgets.find((w) => w.kind === 'image').image)
                    : coverImg(ws.cover)
                }
                alt=""
              />
            </button>
            <div className="pad stack">
              <div>
                <h3>{b.title}</h3>
                <p>
                  {b.widgets.length} thành phần · {b.filters.length} bộ lọc
                </p>
              </div>
              <div className="row">
                <button onClick={() => open(b)}>Xem</button>
                <button onClick={() => nav('/edit/' + b.id)}>Sửa</button>
                <button
                  onClick={() =>
                    nav('/edit/new', {
                      state: { board: { ...b, id: '', title: b.title + ' (bản sao)' } },
                    })
                  }
                >
                  Nhân bản
                </button>
                <button className="danger link" onClick={() => remove(b)}>
                  Xóa
                </button>
              </div>
            </div>
          </div>
        ))}
        <button className="newcard" onClick={newBoard}>
          <Plus size={22} /> Tạo dashboard
        </button>
      </div>
    </>
  )
}
const library = {
  'Đầu trang': ['strip-orders', 'strip-growth', 'strip-operations', 'strip-campaign'],
  'Lĩnh vực': covers.map((name) => 'cover-' + name),
  'Báo cáo': ['report-strategy', 'report-supply', 'report-collaboration', 'report-environment'],
  'Tính năng': [
    'feature-upload',
    'feature-model',
    'feature-metrics',
    'feature-knowledge',
    'feature-database',
    'feature-editor',
  ],
  'Minh họa': ['hero', 'ask', 'welcome'].flatMap((name) => [name + '-light', name + '-dark']),
  Nền: ['frost', 'paper', 'silk', 'stone'].flatMap((name) => [
    'bg-' + name + '-light',
    'bg-' + name + '-dark',
  ]),
}
function WidgetForm({ initial, done, close }) {
  const { request } = useApp(),
    ws = useSpace(),
    cols = allFields(ws)
  const [w, set] = useState(initial)
  const [error, setError] = useState(''),
    [busy, setBusy] = useState(false)
  function change(patch) {
    set((old) => ({ ...old, ...patch }))
  }
  const q = w.query || {}
  const dim = cols.find((c) => c.id === q.dimension)
  const direct = cols.find((c) => c.id === q.metric)
  function query(patch) {
    change({ query: { ...q, ...patch } })
  }
  async function upload(file) {
    if (!file) return
    const body = new FormData()
    body.append('file', file)
    setBusy(true)
    try {
      const r = await request('/image', body)
      change({ image: r.file })
      setError('')
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  async function submit() {
    setBusy(true)
    try {
      if (w.kind === 'chart') {
        await request('/query', q)
        if (!w.title) w.title = describe(ws, q)
      }
      if (w.kind === 'image' && !w.image) throw Error('Chọn một ảnh.')
      done(w)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal
      title={w.kind === 'chart' ? 'Cấu hình biểu đồ' : w.kind === 'text' ? 'Khối văn bản' : 'Chèn ảnh'}
      close={close}
      wide
    >
      <div className="stack">
        <Field title="Tiêu đề">
          <input
            value={w.title}
            onChange={(e) => change({ title: e.target.value })}
            maxLength={150}
            placeholder={q.metric ? describe(ws, q) : 'Tên thành phần'}
          />
        </Field>
        {w.kind === 'chart' && (
          <>
            <div className="formgrid">
              <Field title="Chỉ số hoặc cột dữ liệu">
                <select
                  value={q.metric}
                  onChange={(e) => {
                    const metric = e.target.value
                    const c = cols.find((c) => c.id === metric)
                    query({ metric, op: c?.kind === 'number' ? 'sum' : 'count' })
                  }}
                >
                  <option value="">Chọn trường</option>
                  <optgroup label="Chỉ số">
                    {ws.metrics.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.title}
                      </option>
                    ))}
                  </optgroup>
                  {ws.tables.map((t) => (
                    <optgroup key={t.id} label={t.name}>
                      {t.columns.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name} · {t.name}
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </select>
              </Field>
              <Field title="Kiểu hiển thị">
                <Select
                  value={q.chart}
                  choices={chartNames}
                  onChange={(chart) => {
                    const twoDim = ['stacked', 'grouped', 'heatmap', 'pivot'].includes(chart)
                    const allowsTwo = twoDim || ['line', 'area'].includes(chart)
                    change({
                      query: {
                        ...q,
                        chart,
                        dimension: chart === 'kpi' ? '' : q.dimension,
                        dimension2: allowsTwo ? q.dimension2 || '' : '',
                        series_limit: q.series_limit || 6,
                      },
                      h: chart !== 'kpi' && w.h < 4 ? 7 : w.h,
                      w: chart === 'pivot' && w.w < 8 ? 12 : chart !== 'kpi' && w.w < 3 ? 6 : w.w,
                    })
                  }}
                />
              </Field>
              {direct && (
                <Field title="Phép tổng hợp">
                  <Select
                    choices={Object.fromEntries(
                      Object.entries(opNames).slice(0, direct.kind === 'number' ? 6 : 2)
                    )}
                    value={q.op}
                    onChange={(op) => query({ op })}
                  />
                </Field>
              )}
              {q.chart !== 'kpi' && (
                <>
                  <Field title={['pivot', 'heatmap'].includes(q.chart) ? 'Hàng (Chiều 1)' : 'Nhóm theo'}>
                    <ColumnSelect value={q.dimension} onChange={(dimension) => query({ dimension })} />
                  </Field>
                  {['stacked', 'grouped', 'heatmap', 'pivot', 'line', 'area'].includes(q.chart) && (
                    <Field
                      title={
                        ['line', 'area'].includes(q.chart)
                          ? 'Chuỗi thứ 2 (tùy chọn)'
                          : 'Cột / Chuỗi (Chiều 2)'
                      }
                    >
                      <ColumnSelect
                        placeholder={['line', 'area'].includes(q.chart) ? 'Không chia chuỗi' : 'Chọn cột thứ 2'}
                        value={q.dimension2 || ''}
                        onChange={(dimension2) => query({ dimension2 })}
                      />
                    </Field>
                  )}
                  {(dim?.kind === 'date' || cols.find((c) => c.id === q.dimension2)?.kind === 'date') && (
                    <Field title="Chu kỳ">
                      <Select
                        choices={{ day: 'Ngày', month: 'Tháng', quarter: 'Quý', year: 'Năm' }}
                        value={q.period || 'month'}
                        onChange={(period) => query({ period })}
                      />
                    </Field>
                  )}
                  {dim?.kind !== 'date' && (
                    <>
                      <Field title="Giới hạn nhóm">
                        <input
                          type="number"
                          min="1"
                          max={q.dimension2 ? '30' : '100'}
                          value={q.limit ?? 10}
                          onChange={(e) => query({ limit: Number(e.target.value) })}
                        />
                      </Field>
                      <Field title="Thứ tự">
                        <Select
                          value={q.sort || 'desc'}
                          onChange={(sort) => query({ sort })}
                          choices={{ desc: 'Giảm dần', asc: 'Tăng dần' }}
                        />
                      </Field>
                    </>
                  )}
                  {q.dimension2 && (
                    <Field title="Số chuỗi / cột tối đa">
                      <input
                        type="number"
                        min="1"
                        max="12"
                        value={q.series_limit ?? 6}
                        onChange={(e) => query({ series_limit: Number(e.target.value) })}
                      />
                    </Field>
                  )}
                </>
              )}
            </div>
            <h3>Điều kiện riêng</h3>
            <FilterList filters={q.filters} onChange={(filters) => query({ filters })} />
          </>
        )}
        {w.kind === 'text' && (
          <Field title="Nội dung">
            <textarea
              rows={5}
              value={w.text}
              onChange={(e) => change({ text: e.target.value })}
              maxLength={3000}
            />
          </Field>
        )}
        {w.kind === 'image' ? (
          <>
            <Field title="Ảnh của bạn · PNG, JPEG, WebP tối đa 5 MB">
              <input
                type="file"
                accept=".png,.jpg,.jpeg,.webp"
                onChange={(e) => upload(e.target.files[0])}
              />
            </Field>
            {w.image.startsWith('user-') && <img className="customimg" src={picUrl(w.image)} />}
            <div className="picker stack">
              {Object.entries(library).map(([group, names]) => (
                <div key={group} className="stack smallgap">
                  <h3>{group}</h3>
                  <div className="covergrid">
                    {names.map((n) => (
                      <button
                        key={n}
                        className={w.image === n + '.webp' ? 'chosen' : ''}
                        onClick={() => change({ image: n + '.webp' })}
                      >
                        <img loading="lazy" src={picUrl(n + '.webp')} alt={n} />
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </>
        ) : (
          <label className="row">
            Màu hiển thị{' '}
            <input type="color" value={w.color} onChange={(e) => change({ color: e.target.value })} />
          </label>
        )}
        <Notice error={error} />
        <button disabled={busy} className="primary" onClick={submit}>
          {busy ? 'Đang kiểm tra…' : 'Áp dụng'}
        </button>
      </div>
    </Modal>
  )
}

export function Editor() {
  const ws = useSpace(),
    { update, inform, dirty } = useApp(),
    nav = useNavigate(),
    loc = useLocation()
  const { id } = useParams()
  const [board, set] = useState(
    () => loc.state?.board || ws.boards.find((b) => b.id === id) || freshBoard()
  )
  const [widget, setWidget] = useState(null),
    [busy, setBusy] = useState(false)
  const [past, setPast] = useState([])
  useEffect(() => {
    function guard(e) {
      if (dirty.current) {
        e.preventDefault()
        e.returnValue = ''
      }
    }
    window.addEventListener('beforeunload', guard)
    return () => {
      window.removeEventListener('beforeunload', guard)
      dirty.current = false
    }
  }, [])
  function change(next) {
    dirty.current = true
    setPast((p) => [...p.slice(-19), board])
    set(next)
  }
  function start(kind) {
    if (kind === 'chart' && !ws.tables.length) {
      inform('Hãy nhập dữ liệu trước khi tạo biểu đồ.')
      return
    }
    const first = ws.metrics[0]?.id || allFields(ws)[0]?.id
    setWidget(
      kind === 'chart'
        ? chartCard(
            { metric: first, chart: 'kpi', op: 'count', dimension: '', filters: [] },
            '',
            board.widgets.length
          )
        : { kind, id: uid(), title: '', text: '', image: '', color: '#7163db', w: 6, h: 5, x: 0, y: 0 }
    )
  }
  async function save() {
    setBusy(true)
    try {
      const result = await update('/boards', board)
      dirty.current = false
      localStorage['board_' + ws.id] = result.boards[0].id
      nav('/', { replace: true })
      inform('Đã lưu dashboard')
    } catch (e) {
      inform(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="stack">
      <div className="split">
        <input
          className="titleInput"
          value={board.title}
          aria-label="Tên dashboard"
          maxLength={90}
          onChange={(e) => change({ ...board, title: e.target.value })}
        />
        <div className="row">
          <button
            onClick={() => {
              if (!dirty.current || confirm('Rời trang và bỏ các thay đổi chưa lưu?')) nav('/')
            }}
          >
            Hủy
          </button>
          <button disabled={busy || !board.title.trim()} className="primary" onClick={save}>
            <Check size={16} />
            Lưu dashboard
          </button>
        </div>
      </div>
      <div className="toolbar row">
        <button onClick={() => start('chart')}>+ Biểu đồ</button>
        <button onClick={() => start('text')}>+ Văn bản</button>
        <button onClick={() => start('image')}>+ Ảnh</button>
        <Select
          aria-label="Chọn nền"
          value={board.background}
          onChange={(background) => change({ ...board, background })}
          placeholder="Nền mặc định"
          choices={{ frost: 'Kính mờ', paper: 'Giấy ép', silk: 'Lụa', stone: 'Đá mịn' }}
        />
        <Filters value={board.filters} apply={(filters) => change({ ...board, filters })} />
        <button
          disabled={!past.length}
          onClick={() => {
            set(past.at(-1))
            setPast((p) => p.slice(0, -1))
          }}
        >
          Hoàn tác
        </button>
      </div>
      {!board.widgets.length ? (
        <Blank
          title="Bắt đầu với một biểu đồ"
          desc="Thêm chỉ số, văn bản hoặc ảnh. Kéo tiêu đề để di chuyển, kéo cạnh hoặc góc để đổi kích thước."
        >
          <button className="primary" onClick={() => start('chart')}>
            Thêm biểu đồ
          </button>
        </Blank>
      ) : (
        <Canvas board={board} edit change={change} onEdit={setWidget} />
      )}
      {widget && (
        <WidgetForm
          initial={widget}
          close={() => setWidget(null)}
          done={(w) => {
            const exists = board.widgets.some((c) => c.id === w.id)
            if (exists)
              change({
                ...board,
                widgets: board.widgets.map((c) =>
                  c.id === w.id ? { ...w, x: Math.min(w.x, 12 - w.w) } : c
                ),
              })
            else change(appendWidget(board, w))
            setWidget(null)
          }}
        />
      )}
    </div>
  )
}
