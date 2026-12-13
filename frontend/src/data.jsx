import React, { useState, useEffect } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useSelector } from 'react-redux'
import { api, fmt, allFields, opNames, kinds } from './store'
import {
  useApp,
  useSpace,
  PanelTitle,
  Blank,
  Modal,
  Field,
  ColumnSelect,
  Select,
  Notice,
  FilterList,
} from './common'

import { Analysis } from './analysis'
import { DataGuideModal, QualityBadge, QualityPanel } from './quality'

const SQL_SAMPLES = {
  mysql: {
    label: 'Dùng URL mẫu Rfam (MySQL công khai · EMBL-EBI)',
    url: 'mysql://rfamro:@mysql-rfam-public.ebi.ac.uk:4497/Rfam',
    suggested: ['family', 'clan', 'clan_membership', 'taxonomy'],
    hint: 'Bộ cơ sở dữ liệu công khai nhiều bảng có khóa ngoại (family, clan, clan_membership, taxonomy) — hợp test Treemap, Heatmap, Cột chồng và Pivot.',
  },
  postgresql: {
    label: 'Dùng URL mẫu RNAcentral (PostgreSQL công khai · EMBL-EBI)',
    url: 'postgresql://reader:NWDMCE5xdipIjRrp@hh-pgsql-public.ebi.ac.uk:5432/pfmegrnargs',
    suggested: ['rnc_database', 'rnc_release', 'rnc_taxonomy', 'xref'],
    hint: 'PostgreSQL công khai chỉ đọc nhiều bảng (gợi ý chọn rnc_database, rnc_release, rnc_taxonomy, xref với giới hạn 5.000–20.000 dòng cho nhanh).',
  },
}

function Import({ close, opened }) {
  const ws = useSpace(),
    { update } = useApp(),
    sources = useSelector((s) => s.status.db)
  const [mode, setMode] = useState('file'),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false),
    [showGuide, setShowGuide] = useState(false)
  const [files, setFiles] = useState([]),
    [dbUrl, setDbUrl] = useState(''),
    [dbInfo, setDbInfo] = useState(null),
    [tables, setTables] = useState([]),
    [names, setNames] = useState([]),
    [search, setSearch] = useState(''),
    [rowLimit, setRowLimit] = useState(20000)

  async function connectDb(targetMode, customUrl = '') {
    setBusy(true)
    setError('')
    setTables([])
    setNames([])
    setDbInfo(null)
    try {
      const res = await api('/sources/tables', {
        source: targetMode,
        url: customUrl.trim() || undefined,
      })
      setTables(res.tables || [])
      setDbInfo({ host: res.host, database: res.database })
      const sample = SQL_SAMPLES[targetMode]
      if (sample && customUrl.trim() === sample.url) {
        const picked = sample.suggested.filter((n) => (res.tables || []).includes(n))
        if (picked.length) setNames(picked)
      }
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function select(nextMode) {
    setMode(nextMode)
    setTables([])
    setNames([])
    setDbInfo(null)
    setSearch('')
    setDbUrl('')
    setError('')
    if (nextMode !== 'file' && sources[nextMode]) {
      await connectDb(nextMode, '')
    }
  }

  async function send() {
    setBusy(true)
    setError('')
    try {
      const before = new Set(ws.tables.map((t) => t.id))
      const data = new FormData()
      files.forEach((f) => data.append('files', f))
      const next =
        mode === 'file'
          ? await update('/import', data)
          : await update('/snapshot', {
              source: mode,
              names,
              url: dbUrl.trim() || undefined,
              row_limit: Number(rowLimit) || 20000,
            })
      const added = next.tables.filter((t) => !before.has(t.id))
      opened(added.length ? added : [next.tables.at(-1)])
      close()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const filteredTables = tables.filter((n) =>
    !search.trim() ? true : n.toLowerCase().includes(search.trim().toLowerCase())
  )
  const sample = SQL_SAMPLES[mode]

  return (
    <Modal title="Thêm nguồn dữ liệu" close={close} wide={mode !== 'file'}>
      <div className="stack">
        <div className="row">
          {Object.entries({ file: 'Tải file', mysql: 'MySQL', postgresql: 'PostgreSQL' }).map(
            ([k, v]) => (
              <button
                key={k}
                disabled={busy}
                className={mode === k ? 'chosen' : ''}
                onClick={() => select(k)}
              >
                {v}
              </button>
            )
          )}
        </div>
        {mode === 'file' ? (
          <>
            <label
              className="drop"
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault()
                setFiles([...e.dataTransfer.files])
              }}
            >
              <img alt="" src="/images/feature-upload.webp" />
              <h3>Chọn file hoặc thả vào đây</h3>
              <p>CSV, TSV, Excel (.xlsx), Parquet, JSON, JSONL, SQLite hoặc ZIP</p>
              <input
                type="file"
                accept=".csv,.tsv,.xlsx,.parquet,.json,.jsonl,.db,.sqlite,.sqlite3,.zip"
                multiple
                onChange={(e) => setFiles([...e.target.files])}
              />
            </label>
            {files.map((f, i) => (
              <div key={i} className="split">
                <b>{f.name}</b>
                <small>{fmt(f.size / 1024)} KB</small>
              </div>
            ))}
            <div className="guideBox stack smallgap">
              <div className="split">
                <b>Chuẩn dữ liệu để phân tích chính xác</b>
                <button type="button" className="link" onClick={() => setShowGuide(true)}>
                  Xem hướng dẫn &amp; ví dụ
                </button>
              </div>
              <ul className="guideList compact">
                <li>Bảng phẳng: 1 dòng tiêu đề duy nhất, không gộp ô hay bảng pivot ngang.</li>
                <li>Mỗi file/sheet 1 bảng; không đánh dấu trạng thái bằng màu tô Excel.</li>
                <li>Nhiều file CSV muốn nối cần có cột mã chung (không cần đặt tên giống nhau).</li>
                <li>Lỗi nhẹ (tiền tệ, dấu phẩy, N/A, dòng Tổng cộng, lệch kiểu khóa) hệ thống tự tối ưu.</li>
              </ul>
            </div>
            <p>Tối đa 80 MB mỗi lần, 500.000 dòng và 180 cột mỗi bảng.</p>
          </>
        ) : (
          <div className="stack">
            <Field title={`URL kết nối ${mode === 'mysql' ? 'MySQL' : 'PostgreSQL'} (chỉ đọc)`}>
              <div className="row">
                <input
                  style={{ flex: 1 }}
                  autoComplete="off"
                  value={dbUrl}
                  onChange={(e) => setDbUrl(e.target.value)}
                  placeholder={
                    mode === 'mysql'
                      ? 'mysql://user:password@host:3306/database'
                      : 'postgresql://user:password@host:5432/database'
                  }
                />
                <button
                  disabled={busy || (!dbUrl.trim() && !sources[mode])}
                  onClick={() => connectDb(mode, dbUrl)}
                >
                  {busy && !tables.length ? 'Đang kết nối…' : 'Kết nối & tải bảng'}
                </button>
              </div>
            </Field>
            {sample && (
              <div className="guideBox stack smallgap">
                <div className="split">
                  <b>Thử nhanh cơ sở dữ liệu SQL công khai</b>
                  <button
                    type="button"
                    className="link"
                    disabled={busy}
                    onClick={() => {
                      setDbUrl(sample.url)
                      connectDb(mode, sample.url)
                    }}
                  >
                    {sample.label}
                  </button>
                </div>
                <small>{sample.hint}</small>
              </div>
            )}
            <small>
              Kết nối luôn chạy ở chế độ chỉ đọc (READ ONLY) và tạo bản sao cục bộ vào DuckDB. Mật khẩu
              trong URL không được lưu lại.
              {sources[mode] ? ` (Đã có sẵn FORMA_${mode.toUpperCase()}_URL trên máy chủ.)` : ''}
            </small>
            {dbInfo && (
              <>
                <div className="split">
                  <span className="qBadge ready">
                    Đã kết nối · {dbInfo.host} / {dbInfo.database} · {tables.length} bảng
                  </span>
                  <div className="row">
                    <small>Giới hạn mỗi bảng</small>
                    <Select
                      value={String(rowLimit)}
                      choices={{
                        5000: '5.000 dòng',
                        10000: '10.000 dòng',
                        20000: '20.000 dòng',
                        50000: '50.000 dòng',
                        100000: '100.000 dòng',
                        500000: '500.000 dòng',
                      }}
                      onChange={(v) => setRowLimit(Number(v))}
                    />
                  </div>
                </div>
                <div className="split">
                  <input
                    style={{ flex: 1 }}
                    placeholder="Tìm tên bảng…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                  <small>Đã chọn {names.length} / 10 bảng</small>
                </div>
                <div className="sqlTableList">
                  {filteredTables.map((n) => {
                    const checked = names.includes(n)
                    return (
                      <label className="row" key={n}>
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={!checked && names.length >= 10}
                          onChange={(e) =>
                            setNames(e.target.checked ? [...names, n] : names.filter((a) => a !== n))
                          }
                        />
                        <span>{n}</span>
                      </label>
                    )
                  })}
                  {!filteredTables.length && <small>Không tìm thấy bảng khớp từ khóa.</small>}
                </div>
              </>
            )}
          </div>
        )}
        <Notice error={error} />
        <button
          className="primary"
          disabled={busy || !(mode === 'file' ? files : names).length}
          onClick={send}
        >
          {busy ? 'Đang nhập dữ liệu…' : 'Nhập vào workspace này'}
        </button>
      </div>
      {showGuide && <DataGuideModal close={() => setShowGuide(false)} />}
    </Modal>
  )
}
export function Sources() {
  const ws = useSpace(),
    { request, update, inform, openSpaces } = useApp(),
    loc = useLocation(),
    nav = useNavigate()
  const [show, setShow] = useState(false),
    [showGuide, setShowGuide] = useState(false),
    [selected, set] = useState(''),
    [view, setView] = useState('rows')
  const [review, setReview] = useState(false)
  const [rows, setRows] = useState([]),
    [err, setErr] = useState('')
  const table = ws.tables.find((t) => t.id === selected) || ws.tables[0]
  useEffect(() => {
    if (loc.state?.upload) {
      setShow(true)
      nav('/data', { replace: true, state: null })
    }
  }, [loc.key])
  useEffect(() => {
    let active = true
    setRows([])
    setErr('')
    if (table)
      request('/tables/' + table.id)
        .then((data) => {
          if (active) setRows(data)
        })
        .catch((e) => setErr(e.message))
    return () => {
      active = false
    }
  }, [table?.id, table?.rows, request])

  async function deleteTable() {
    if (!table || !confirm(`Gỡ bảng “${table.name}” khỏi workspace?`)) return
    setErr('')
    try {
      await update('/tables/' + table.id, undefined, 'DELETE')
      set('')
      setView('rows')
      inform('Đã gỡ bảng ' + table.name)
    } catch (e) {
      setErr(e.message)
    }
  }

  return (
    <>
      <PanelTitle title="Nguồn dữ liệu" desc={ws.name + ' · ' + ws.tables.length + ' bảng'}>
        <button onClick={() => setShowGuide(true)}>Chuẩn dữ liệu</button>
        <button onClick={openSpaces}>Đổi hoặc tạo workspace</button>
      </PanelTitle>
      {table ? (
        <div className="stack">
          <div className="tabletabs">
            {ws.tables.map((t) => (
              <button
                className={t.id === table.id ? 'chosen' : ''}
                onClick={() => set(t.id)}
                key={t.id}
              >
                <b>{t.name}</b>
                <small>{fmt(t.rows)} dòng</small>
                {t.quality && t.quality.status !== 'ready' && (
                  <QualityBadge quality={t.quality} compact />
                )}
              </button>
            ))}
            <button onClick={() => setShow(true)}>+ Thêm bảng</button>
          </div>
          <div className="box pad stack">
            <div className="split">
              <div>
                <div className="row">
                  <h2>{table.name}</h2>
                  <QualityBadge quality={table.quality} />
                </div>
                {table.profile && (
                  <p>
                    {ws.default_table === table.id ? 'Bảng chính · ' : ''}
                    {table.profile.grain || 'Đã lưu cấu hình phân tích'}
                  </p>
                )}
                <p>
                  {table.origin} · {fmt(table.rows)} dòng · {table.columns.length} cột
                </p>
              </div>
              <div className="row">
                <button className={view === 'rows' ? 'chosen' : ''} onClick={() => setView('rows')}>
                  Xem trước
                </button>
                <button
                  className={view === 'profile' ? 'chosen' : ''}
                  onClick={() => setView('profile')}
                >
                  Cấu trúc cột
                </button>
                <button
                  className={view === 'quality' ? 'chosen' : ''}
                  onClick={() => setView('quality')}
                >
                  Chất lượng &amp; Làm sạch
                  {table.quality?.issues?.length ? ` (${table.quality.issues.length})` : ''}
                </button>
              </div>
            </div>
            <Notice error={err} />
            {view === 'quality' ? (
              <QualityPanel
                table={table}
                onOpenAnalysis={() => setReview(true)}
                onDeleteTable={deleteTable}
              />
            ) : (
              <div className="scroll dataTable">
                {view === 'rows' ? (
                  <table>
                    <thead>
                      <tr>
                        {table.columns.map((c) => (
                          <th key={c.id}>
                            {c.name}
                            <small>{kinds[c.kind]}</small>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((r, i) => (
                        <tr key={i}>
                          {r.map((v, j) => (
                            <td key={j}>{v ?? '—'}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <table>
                    <thead>
                      <tr>
                        <th>Tên cột</th>
                        <th>Kiểu</th>
                        <th>Giá trị khác nhau</th>
                        <th>Ô trống</th>
                        <th>Phạm vi / Mẫu phổ biến</th>
                      </tr>
                    </thead>
                    <tbody>
                      {table.columns.map((c) => (
                        <tr key={c.id}>
                          <td>
                            <b>{c.name}</b>
                            {c.description && <small style={{ display: 'block' }}>{c.description}</small>}
                          </td>
                          <td>{kinds[c.kind]}</td>
                          <td>{fmt(c.distinct)}</td>
                          <td>{fmt(c.missing)}</td>
                          <td>
                            {c.start
                              ? c.start + ' → ' + c.end
                              : c.kind === 'number' && c.min != null
                                ? `${fmt(c.min)} → ${fmt(c.max)}`
                                : c.top_values?.length
                                  ? c.top_values
                                      .slice(0, 3)
                                      .map((v) => v.value)
                                      .join(', ')
                                  : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            )}
            <div className="split">
              <div className="row">
                <p>
                  {view === 'rows'
                    ? 'Hiển thị tối đa 30 dòng đầu.'
                    : view === 'quality'
                      ? 'Đánh giá chất lượng và quy tắc làm sạch chạy trên toàn bộ bảng.'
                      : 'Thống kê trên toàn bộ bảng.'}
                </p>
                <button className="link danger" onClick={deleteTable}>
                  Gỡ bảng
                </button>
              </div>
              <div className="row">
                <Link className="btn" to="/model">
                  Liên kết bảng
                </Link>
                <Link className="btn" to="/metrics">
                  Tạo chỉ số
                </Link>
                <button className="primary" onClick={() => setReview(true)}>
                  Phân tích bảng
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : (
        <Blank
          title="Thêm nguồn dữ liệu"
          desc="Mỗi file hoặc sheet tạo một bảng riêng."
          img="feature-upload"
        >
          <div className="row">
            <button className="primary" onClick={() => setShow(true)}>
              Chọn nguồn
            </button>
            <button onClick={() => setShowGuide(true)}>Xem chuẩn dữ liệu</button>
          </div>
        </Blank>
      )}
      {review && table && (
        <Analysis key={table.id} table={table} onSwitch={set} close={() => setReview(false)} />
      )}
      {show && (
        <Import
          close={() => setShow(false)}
          opened={(added) => {
            if (added.length >= 2) {
              inform(
                `Đã nhập ${added.length} bảng. Hệ thống đang kiểm tra liên kết và gợi ý gộp bảng.`
              )
              nav('/model')
              return
            }
            const first = added[0]
            if (!first) return
            set(first.id)
            if (first.quality && first.quality.status !== 'ready') {
              setView('quality')
              inform(first.quality.summary)
            } else {
              setView('rows')
              setReview(true)
            }
          }}
        />
      )}
      {showGuide && <DataGuideModal close={() => setShowGuide(false)} />}
    </>
  )
}

export function Model() {
  const ws = useSpace(),
    { request, update, inform } = useApp(),
    cols = allFields(ws)
  const [many, setMany] = useState(''),
    [one, setOne] = useState(''),
    [busy, setBusy] = useState(false),
    [loadingSug, setLoadingSug] = useState(false),
    [suggestions, setSuggestions] = useState({ links: [], unions: [] }),
    [removeSources, setRemoveSources] = useState(true)

  const sig = JSON.stringify([ws.tables.map((t) => [t.id, t.rows, t.columns.length]), ws.links])
  useEffect(() => {
    let live = true
    if (ws.tables.length < 2) {
      setSuggestions({ links: [], unions: [] })
      return
    }
    setLoadingSug(true)
    request('/relations/suggestions')
      .then((data) => {
        if (live) setSuggestions(data)
      })
      .catch(() => {
        if (live) setSuggestions({ links: [], unions: [] })
      })
      .finally(() => {
        if (live) setLoadingSug(false)
      })
    return () => {
      live = false
    }
  }, [sig, request, ws.tables.length])

  function name(id) {
    const c = cols.find((c) => c.id === id)
    return c ? c.table + '.' + c.name : id
  }

  async function send(l, remove = false) {
    if (remove && !confirm('Gỡ liên kết bảng này?')) return
    setBusy(true)
    try {
      if (remove) await update('/links/' + l.many + '?one=' + l.one, undefined, 'DELETE')
      else await update('/links', { many: l.many, one: l.one, auto_fix: !!l.auto_fix })
      setMany('')
      setOne('')
      inform(
        remove
          ? 'Đã gỡ liên kết'
          : l.auto_fix
            ? 'Đã tự đồng bộ khóa và xác nhận liên kết'
            : 'Đã xác nhận liên kết'
      )
    } catch (e) {
      inform(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function runUnion(group) {
    setBusy(true)
    try {
      await update('/tables/union', {
        table_ids: group.table_ids,
        name: group.suggested_name,
        remove_sources: removeSources,
      })
      inform('Đã gộp thành bảng ' + group.suggested_name)
    } catch (e) {
      inform(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PanelTitle
        title="Mô hình dữ liệu"
        desc="Tự động dò khóa liên kết giữa nhiều bảng CSV/SQL theo giá trị thực tế và gợi ý gộp file cùng cấu trúc."
      />
      {ws.tables.length < 2 ? (
        <Blank
          title="Cần ít nhất hai bảng"
          desc="Nhập thêm dữ liệu để tạo quan hệ hoặc gộp bảng."
          img="feature-model"
        >
          <Link to="/data" className="btn">
            Nguồn dữ liệu
          </Link>
        </Blank>
      ) : (
        <div className="stack">
          {suggestions.unions.length > 0 && (
            <div className="box pad stack unionBox">
              <div className="split">
                <div>
                  <h3>Phát hiện bảng cùng cấu trúc (Gợi ý gộp dọc)</h3>
                  <p>
                    Các bảng dưới đây có bộ cột giống nhau (ví dụ dữ liệu tách theo tháng/chi nhánh).
                    Gộp thành 1 bảng sẽ giúp phân tích xuyên suốt và tự thêm cột “Nguồn dữ liệu”.
                  </p>
                </div>
                <label className="row">
                  <input
                    type="checkbox"
                    checked={removeSources}
                    onChange={(e) => setRemoveSources(e.target.checked)}
                  />
                  Gỡ các bảng lẻ sau khi gộp
                </label>
              </div>
              {suggestions.unions.map((u, idx) => (
                <div className="split proposed" key={idx}>
                  <div>
                    <b>
                      {u.table_names.join(' + ')} → {u.suggested_name}
                    </b>
                    <small>
                      Tổng {fmt(u.total_rows)} dòng · {u.common_columns.length} cột chung
                    </small>
                  </div>
                  <button className="primary" disabled={busy} onClick={() => runUnion(u)}>
                    {busy ? 'Đang gộp…' : 'Gộp thành 1 bảng'}
                  </button>
                </div>
              ))}
            </div>
          )}

          <div className="box pad stack">
            <div className="split">
              <h3>Liên kết đã xác nhận</h3>
              {loadingSug && <small>Đang quét khớp giá trị giữa các bảng…</small>}
            </div>
            {!ws.links.length && <p>Chưa có liên kết nào.</p>}
            {ws.links.map((l) => (
              <div className="relation" key={l.many + l.one}>
                <b>{name(l.many)}</b>
                <span>N ───── 1</span>
                <b>{name(l.one)}</b>
                <small>
                  {fmt(l.matched)} / {fmt(ws.tables.find((t) => t.id === l.many.split('.')[0])?.rows)}{' '}
                  dòng khớp
                </small>
                <button className="link danger" disabled={busy} onClick={() => send(l, true)}>
                  Gỡ
                </button>
              </div>
            ))}

            {suggestions.links.length > 0 && (
              <div className="stack smallgap">
                <h3>Gợi ý liên kết tự động ({suggestions.links.length})</h3>
                {suggestions.links.map((l) => {
                  const needsFix = l.type_mismatch || l.one_needs_dedup
                  return (
                    <div className="split proposed" key={l.one + l.many}>
                      <div>
                        <div className="row">
                          <b>
                            {l.many_table}.{l.many_column} ({l.cardinality === '1:1' ? '1' : 'N'}) →{' '}
                            {l.one_table}.{l.one_column} (1)
                          </b>
                          <span className="qBadge ready">
                            Tin cậy {Math.round(l.confidence * 100)}%
                          </span>
                          {needsFix && <span className="qBadge warn">Cần đồng bộ khóa</span>}
                        </div>
                        <small>{l.reason}</small>
                      </div>
                      <button
                        className={needsFix ? 'primary' : ''}
                        disabled={busy}
                        onClick={() => send({ ...l, auto_fix: needsFix })}
                      >
                        {needsFix ? 'Tự đồng bộ khóa & liên kết' : 'Xác nhận'}
                      </button>
                    </div>
                  )
                })}
              </div>
            )}

            <div className="formgrid">
              <Field title="Phía nhiều (N)">
                <ColumnSelect value={many} onChange={setMany} />
              </Field>
              <Field title="Khóa duy nhất (1)">
                <ColumnSelect value={one} onChange={setOne} />
              </Field>
            </div>
            <div className="row">
              <button
                className="primary"
                disabled={busy || !one || !many}
                onClick={() => send({ one, many, auto_fix: false })}
              >
                Kiểm tra và liên kết
              </button>
              <button
                disabled={busy || !one || !many}
                onClick={() => send({ one, many, auto_fix: true })}
              >
                Tự đồng bộ kiểu/khóa &amp; liên kết
              </button>
            </div>
          </div>
          <div className="cards">
            {ws.tables.map((t) => (
              <div key={t.id} className="box pad">
                <div className="split">
                  <h3>{t.name}</h3>
                  <QualityBadge quality={t.quality} compact />
                </div>
                <p>{fmt(t.rows)} dòng</p>
                <div className="fields">
                  {t.columns.map((c) => (
                    <div className="split" key={c.id}>
                      <span>{c.name}</span>
                      <small>
                        {ws.links.some((l) => l.one === c.id)
                          ? 'Khóa 1'
                          : ws.links.some((l) => l.many === c.id)
                            ? 'Khóa N'
                            : kinds[c.kind]}
                      </small>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  )
}
const newMetric = {
  id: '',
  title: '',
  op: 'sum',
  field: '',
  other: '',
  value: '',
  description: '',
  aliases: '',
  unit: '',
  filters: [],
}
function MetricForm({ initial, close }) {
  const [m, set] = useState(initial),
    [error, setError] = useState('')
  const { update } = useApp()
  const change = (p) => set({ ...m, ...p })
  const binary = ['ratio', 'product', 'per_distinct'].includes(m.op)
  const conditional = ['match', 'share'].includes(m.op)
  async function save(e) {
    e.preventDefault()
    try {
      await update('/metrics', {
        ...m,
        other: binary ? m.other : '',
        value: conditional ? m.value : '',
        filters: (m.filters || []).filter(
          (f) => f.field && (['is_null', 'not_null'].includes(f.op) || f.value)
        ),
      })
      close()
    } catch (e) {
      setError(e.message)
    }
  }
  return (
    <Modal title={m.id ? 'Sửa chỉ số' : 'Định nghĩa chỉ số'} close={close} wide>
      <form className="stack" onSubmit={save}>
        <div className="formgrid">
          <Field title="Tên hiển thị">
            <input
              placeholder="Doanh số"
              required
              value={m.title}
              onChange={(e) => change({ title: e.target.value })}
            />
          </Field>
          <Field title="Đơn vị">
            <input
              placeholder="₫, USD, %, lượt…"
              value={m.unit}
              onChange={(e) => change({ unit: e.target.value })}
            />
          </Field>
          <Field title="Công thức">
            <Select choices={opNames} value={m.op} onChange={(op) => change({ op })} />
          </Field>
          <Field title="Cột A">
            <ColumnSelect required value={m.field} onChange={(field) => change({ field, other: '' })} />
          </Field>
          {binary && (
            <Field title="Cột B" span>
              <ColumnSelect
                required
                test={(c) => c.id.split('.')[0] === m.field.split('.')[0]}
                value={m.other}
                onChange={(other) => change({ other })}
              />
            </Field>
          )}
          {conditional && (
            <Field title="Giá trị khớp chính xác" span>
              <input required value={m.value} onChange={(e) => change({ value: e.target.value })} />
            </Field>
          )}
          <Field title="Tên gọi khác, ngăn cách bằng dấu phẩy" span>
            <input
              placeholder="tiền bán hàng, giá trị hàng hóa"
              value={m.aliases}
              onChange={(e) => change({ aliases: e.target.value })}
            />
          </Field>
          <Field title="Định nghĩa và lưu ý nghiệp vụ" span>
            <textarea
              rows={4}
              value={m.description}
              onChange={(e) => change({ description: e.target.value })}
            />
          </Field>
          <div className="span stack smallgap">
            <span style={{ fontSize: 12, fontWeight: 500, color: 'var(--body)' }}>
              Điều kiện lọc mặc định (tùy chọn — ví dụ: bỏ đơn đã hủy)
            </span>
            <FilterList
              filters={m.filters || []}
              onChange={(filters) => change({ filters })}
              max={5}
            />
          </div>
        </div>
        <p>Công thức quyết định kết quả SQL. Tên gọi và định nghĩa giúp trợ lý tìm đúng chỉ số.</p>
        <Notice error={error} />
        <button className="primary">Lưu chỉ số</button>
      </form>
    </Modal>
  )
}

export function Metrics() {
  const ws = useSpace(),
    [m, set] = useState(null),
    fields = allFields(ws)
  function name(id) {
    const c = fields.find((c) => c.id === id)
    return c ? c.table + '.' + c.name : ''
  }
  return (
    <>
      <PanelTitle title="Chỉ số" desc="Công thức và tên gọi nghiệp vụ của workspace này.">
        <button className="primary" disabled={!fields.length} onClick={() => set(newMetric)}>
          + Chỉ số
        </button>
      </PanelTitle>
      {!ws.metrics.length ? (
        <Blank
          title="Định nghĩa phép tính dùng chung"
          desc="Đặt tên, đơn vị và công thức để dùng lại trên mọi dashboard."
          img="feature-metrics"
        >
          {fields.length ? (
            <button onClick={() => set(newMetric)}>Thêm chỉ số</button>
          ) : (
            <Link className="btn" to="/data">
              Nhập dữ liệu
            </Link>
          )}
        </Blank>
      ) : (
        <div className="cards">
          {ws.metrics.map((metric) => (
            <article className="box pad stack" key={metric.id}>
              <div className="split">
                <h3>{metric.title}</h3>
                <button className="link" onClick={() => set(metric)}>
                  Sửa
                </button>
              </div>
              <div className="formula">
                {opNames[metric.op]} · {name(metric.field)} {metric.other && ' / ' + name(metric.other)}{' '}
                {metric.value && '= ' + metric.value}
              </div>
              <p>{metric.description || metric.unit}</p>
              {metric.aliases && <small>{metric.aliases}</small>}
            </article>
          ))}
        </div>
      )}
      {m && <MetricForm initial={m} close={() => set(null)} />}
    </>
  )
}
