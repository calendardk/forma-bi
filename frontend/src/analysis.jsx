import React, { useState, useEffect } from 'react'
import { useNavigate, Link } from 'react-router-dom'
import { useSelector } from 'react-redux'
import { Modal, Field, Select, Notice, useSpace, useApp } from './common'
import {
  fmt,
  kinds,
  opNames,
  chartNames,
  describe,
  freshBoard,
  chartCard,
  appendWidget,
  allFields,
} from './store'

const names = {
  identifier: 'Mã nhận diện',
  date: 'Thời gian',
  category: 'Phân nhóm',
  calendar: 'Kỳ lịch',
  amount: 'Giá trị',
  quantity: 'Số lượng',
  average: 'Đo lường',
  rate: 'Tỷ lệ',
  snapshot: 'Đơn giá hoặc số dư',
  empty: 'Cột trống',
  unknown: 'Chưa rõ cách tính',
}
function rawOps(c, role) {
  if (!c || c.kind !== 'number' || ['identifier', 'calendar'].includes(role))
    return { distinct: opNames.distinct }
  const ops = { avg: opNames.avg, min: opNames.min, max: opNames.max, distinct: opNames.distinct }
  return role === 'rate' ? ops : { sum: opNames.sum, ...ops }
}
function makeBoard(ws, table, queries) {
  let board = { ...freshBoard(), title: ('Tổng quan · ' + table.name).slice(0, 90) }
  const kpis = queries.filter((q) => q.chart === 'kpi').length
  const plots = queries.length - kpis
  queries.forEach((q, index) => {
    const widget = chartCard(q, describe(ws, q), index)
    if (q.chart === 'kpi') widget.w = 12 / kpis
    else if (plots === 1 || (plots === 3 && index === kpis)) widget.w = 12
    board = appendWidget(board, widget)
  })
  return board
}
export function Analysis({ table, close, onSwitch }) {
  const ws = useSpace(),
    { request, update, inform } = useApp(),
    providers = useSelector((s) => s.status.providers),
    nav = useNavigate()
  const [profile, setProfile] = useState(null),
    [result, setResult] = useState(null)
  const [error, setError] = useState(''),
    [updating, setUpdating] = useState(true),
    [saving, setSaving] = useState(false),
    [aiLoading, setAiLoading] = useState(false),
    [aiNote, setAiNote] = useState('')
  const aiProvider = providers.gemini ? 'gemini' : providers.openai ? 'openai' : ''
  const path = '/tables/' + table.id
  useEffect(() => {
    if (profile && result?.profile === profile) return
    let active = true
    const timer = setTimeout(
      async () => {
        try {
          const response = await request(path + '/analysis', profile || undefined, 'POST')
          if (!active) return
          const computed = profile || response.profile
          setResult({ ...response, profile: computed })
          if (!profile) setProfile(computed)
        } catch (e) {
          if (active) setError(e.message)
        } finally {
          if (active) setUpdating(false)
        }
      },
      profile ? 250 : 0
    )
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [path, request, profile])
  function change(patch) {
    setUpdating(true)
    setError('')
    setProfile({ ...profile, ...patch })
  }
  async function runAiDescribe() {
    if (!aiProvider) return
    setAiLoading(true)
    setError('')
    try {
      const suggestion = await request(path + '/ai-describe?provider=' + aiProvider, {}, 'POST')
      if (suggestion.grain) change({ grain: suggestion.grain })
      for (const col of suggestion.columns || []) {
        await update(path + '/columns', {
          column_id: col.id,
          role: col.role || '',
          description: col.description || '',
        })
      }
      let added = 0
      const existingTitles = new Set(ws.metrics.map((m) => m.title.toLowerCase()))
      for (const m of suggestion.metrics || []) {
        if (existingTitles.has(m.title.toLowerCase())) continue
        try {
          await update('/metrics', {
            id: '',
            title: m.title,
            field: m.field,
            op: m.op,
            other: m.other || '',
            value: m.value || '',
            unit: m.unit || '',
            aliases: m.aliases || '',
            description: m.description || '',
            filters: [],
          })
          added += 1
        } catch {
          // Skip metrics that fail strict validation
        }
      }
      setAiNote(
        `AI nhận diện lĩnh vực: ${suggestion.domain || 'Đa ngành'}` +
          (added ? ` · Đã thêm ${added} chỉ số gợi ý.` : ' · Đã cập nhật mô tả cột.')
      )
      inform('Đã áp dụng đề xuất ngữ nghĩa từ AI')
    } catch (e) {
      setError(e.message)
    } finally {
      setAiLoading(false)
    }
  }
  async function save(open) {
    setSaving(true)
    try {
      const next = await update(path + '/profile', profile)
      close()
      if (open) nav('/edit/new', { state: { board: makeBoard(next, table, result.queries) } })
      inform('Đã lưu cách phân tích bảng ' + table.name)
    } catch (e) {
      setError(e.message)
    } finally {
      setSaving(false)
    }
  }
  const roles = result?.roles || {}
  const columns = table.columns.filter((c) => c.distinct)
  const reachable = allFields(ws).filter(
    (c) => result?.related.includes(c.id.split('.')[0]) && c.distinct
  )
  const options = (cols) =>
    Object.fromEntries(
      cols.map((c) => [c.id, (c.table && c.table !== table.name ? c.table + ' · ' : '') + c.name])
    )
  const groups = options(reachable.filter((c) => c.kind !== 'date' && c.distinct >= 2))
  const metrics = ws.metrics.filter((m) => m.field.split('.')[0] === table.id)
  const measure = columns.find((c) => c.id === profile?.metric)
  const metric = metrics.find((m) => m.id === profile?.metric)
  const time = reachable.find((c) => c.id === profile?.time)
  function pick(id) {
    const c = columns.find((c) => c.id === id),
      role = roles[id]
    const op = !c
      ? 'count'
      : ['snapshot', 'average', 'rate', 'unknown'].includes(role)
        ? 'avg'
        : Object.keys(rawOps(c, role))[0]
    change({ metric: id, op })
  }
  return (
    <Modal wide title="Phân tích bảng" close={close}>
      <div className="analysis stack">
        <div className="split analysisTop">
          <div className="row">
            <b>Bảng chính</b>
            <Select
              aria-label="Bảng chính"
              disabled={saving}
              choices={Object.fromEntries(ws.tables.map((t) => [t.id, t.name]))}
              value={table.id}
              onChange={onSwitch}
            />
            <small>
              {fmt(table.rows)} dòng · {table.columns.length} cột
            </small>
          </div>
          <div className="row">
            {aiProvider && (
              <button disabled={saving || aiLoading} onClick={runAiDescribe}>
                {aiLoading ? 'AI đang đọc bảng…' : 'AI gợi ý ngữ nghĩa & KPI'}
              </button>
            )}
            <small>{table.profile ? 'Đã xác nhận' : 'Đề xuất tự động'}</small>
          </div>
        </div>
        {aiNote && <p className="aiNote">{aiNote}</p>}
        {profile && result ? (
          <div className="analysisBody">
            <fieldset disabled={saving} className="stack">
              <Field title="Mỗi dòng trong bảng là gì?">
                <input
                  value={profile.grain}
                  maxLength={160}
                  placeholder="Ví dụ, một mặt hàng trong đơn"
                  onChange={(e) => change({ grain: e.target.value })}
                />
              </Field>
              <div className="formgrid">
                <Field title="Chỉ số chính" span={!measure}>
                  <select value={profile.metric} onChange={(e) => pick(e.target.value)}>
                    <option value="">Số dòng của bảng</option>
                    {metrics.length > 0 && (
                      <optgroup label="Chỉ số đã định nghĩa">
                        {metrics.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.title}
                          </option>
                        ))}
                      </optgroup>
                    )}
                    <optgroup label="Cột dữ liệu">
                      {columns.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name} · {names[roles[c.id]]}
                        </option>
                      ))}
                    </optgroup>
                  </select>
                </Field>
                {measure && (
                  <Field title="Phép tính">
                    <Select
                      choices={rawOps(measure, roles[measure.id])}
                      value={profile.op}
                      onChange={(op) => change({ op })}
                    />
                  </Field>
                )}
                {metric && (
                  <p className="span">
                    {opNames[metric.op]} · {metric.description || metric.title}
                  </p>
                )}
                <Field title="Cột đếm duy nhất" span>
                  <Select
                    value={profile.entity}
                    onChange={(entity) => change({ entity })}
                    placeholder="Bỏ qua"
                    choices={options(columns)}
                  />
                </Field>
                <Field title="Thời gian">
                  <Select
                    value={profile.time}
                    onChange={(time) => change({ time })}
                    placeholder="Không dùng"
                    choices={options(reachable.filter((c) => c.kind === 'date'))}
                  />
                </Field>
                <Field title="Chu kỳ">
                  <Select
                    disabled={!time}
                    value={profile.period}
                    choices={{ day: 'Ngày', month: 'Tháng', quarter: 'Quý', year: 'Năm' }}
                    onChange={(period) => change({ period })}
                  />
                </Field>
                <Field title="Phân nhóm">
                  <Select
                    value={profile.group}
                    onChange={(group) => change({ group })}
                    placeholder="Không dùng"
                    choices={groups}
                  />
                </Field>
                <Field title="Nhóm thứ hai">
                  <Select
                    value={profile.secondary}
                    onChange={(secondary) => change({ secondary })}
                    placeholder="Không dùng"
                    choices={groups}
                  />
                </Field>
              </div>
              <div className="row">
                {ws.tables.length > 1 && <Link to="/model">Kiểm tra liên kết</Link>}
                <Link to="/metrics">Định nghĩa chỉ số</Link>
              </div>
            </fieldset>
            <section className="analysisPreview stack">
              <div className="split">
                <h3>Bản nháp dashboard</h3>
                <small role="status">
                  {updating ? 'Đang tính…' : error ? 'Cần kiểm tra' : 'Đã truy vấn'}
                </small>
              </div>
              {!error && (
                <div className="stack smallgap" style={{ opacity: updating ? 0.45 : 1 }}>
                  {result.queries.map((q, i) => (
                    <div key={i} className="split proposed">
                      <div>
                        <small>{chartNames[q.chart]}</small>
                        <b>{describe(ws, q)}</b>
                      </div>
                      <b>
                        {fmt(result.values[i])}{' '}
                        {q.dimension ? 'nhóm' : ws.metrics.find((m) => m.id === q.metric)?.unit}
                      </b>
                    </div>
                  ))}
                </div>
              )}
              {time && (
                <small>
                  {time.name} · {time.start} → {time.end}
                </small>
              )}
              {!error && result.warnings.length > 0 && (
                <div className="notes stack smallgap">
                  {result.warnings.map((text, i) => (
                    <p key={i}>{text}</p>
                  ))}
                </div>
              )}
              <Notice error={error} />
              <details>
                <summary>Kiểm tra vai trò của {table.columns.length} cột</summary>
                <div className="scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Cột</th>
                        <th>Gợi ý</th>
                        <th>Trống</th>
                      </tr>
                    </thead>
                    <tbody>
                      {table.columns.map((c) => (
                        <tr key={c.id}>
                          <td>
                            {c.name}
                            <small> · {kinds[c.kind]}</small>
                          </td>
                          <td>{names[roles[c.id]]}</td>
                          <td>{fmt(c.missing)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            </section>
          </div>
        ) : error ? (
          <Notice error={error} />
        ) : (
          <p>Đang kiểm tra các cột và tính thử chỉ số…</p>
        )}
        <div className="split analysisFooter">
          <p>Trợ lý sẽ dùng bảng này khi hỏi tổng quan.</p>
          <div className="row">
            <button disabled={saving || updating || !!error || !profile} onClick={() => save(false)}>
              Lưu cấu hình
            </button>
            <button
              disabled={saving || updating || !!error || !profile}
              className="primary"
              onClick={() => save(true)}
            >
              {saving ? 'Đang lưu…' : 'Xác nhận và mở bản nháp'}
            </button>
          </div>
        </div>
      </div>
    </Modal>
  )
}
