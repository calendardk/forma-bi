import React, { useState, useEffect, useRef } from 'react'
import { useNavigate, useLocation, Link } from 'react-router-dom'
import { useSelector, useDispatch } from 'react-redux'
import { api, actions, fmt, describe, freshBoard, chartCard, appendWidget, askStream } from './store'
import { useSpace, useApp, AskInput, Field, PanelTitle, Modal, Select, Notice } from './common'
import { ChartCard } from './charts'

const providers = { local: 'Cục bộ · Theo quy tắc', openai: 'OpenAI', gemini: 'Gemini' }
function RagBadge() {
  const state = useSelector((s) => s.status.rag)
  return (
    <div className="badge">
      <i className={state === 'ready' ? 'green' : ''} />
      {state === 'ready' ? 'BM25 + Vector' : state === 'loading' ? 'Đang nạp vector…' : 'Tìm kiếm BM25'}
    </div>
  )
}
function Quotes({ items }) {
  return (
    <div className="stack smallgap">
      {items.map((r, i) => (
        <div key={i} className="source">
          <b>
            {r.rank}. {r.title}
          </b>{' '}
          <small> · {{ metric: 'Chỉ số', table: 'Bảng', doc: 'Tài liệu' }[r.kind]}</small>
          <p>{r.text}</p>
        </div>
      ))}
    </div>
  )
}

function Conversation({ entry }) {
  const ws = useSpace(),
    nav = useNavigate()
  const [choose, setChoose] = useState(false)
  const queries = entry.queries || []
  const widgets = queries.map((q, i) => chartCard(q, describe(ws, q), i))
  const mode =
    entry.mode || (queries.length >= 3 ? 'dashboard' : queries.length ? 'query' : 'answer')
  const isDashboard = mode === 'dashboard' && widgets.length > 0
  const draftTitle = entry.board_title || entry.text.slice(0, 75)

  function add(board) {
    let draft = board || { ...freshBoard(), title: draftTitle }
    widgets.forEach((w) => {
      draft = appendWidget(draft, w)
    })
    nav('/edit/' + (draft.id || 'new'), { state: { board: draft } })
  }
  return (
    <article className="thread">
      <div className="bubble">{entry.text}</div>
      <div className="reply">
        <div className="row">
          <b>Forma</b>
          <small>
            {providers[entry.provider]}
            {entry.model ? ' · ' + entry.model : ''}
          </small>
          {isDashboard && <span className="qBadge ready">Bản nháp Dashboard</span>}
        </div>
        {entry.message && <div className="message">{entry.message}</div>}
        {isDashboard ? (
          <section className="dashboardDraft stack">
            <div className="split">
              <div>
                <h3>{draftTitle}</h3>
                <small>{widgets.length} thành phần · Dữ liệu thật từ DuckDB</small>
              </div>
              <div className="row">
                <button className="primary" onClick={() => add(null)}>
                  Mở &amp; lưu Dashboard
                </button>
                {!!ws.boards.length && (
                  <button onClick={() => setChoose(true)}>Thêm vào dashboard</button>
                )}
              </div>
            </div>
            <div className="responseCharts">
              {widgets.map((w, i) => (
                <div className={w.query.chart === 'kpi' ? 'responseKpi' : 'responsePlot'} key={i}>
                  <ChartCard widget={w} insight />
                </div>
              ))}
            </div>
          </section>
        ) : (
          widgets.length > 0 && (
            <>
              <div className="responseCharts focused">
                {widgets.map((w, i) => (
                  <div className={w.query.chart === 'kpi' ? 'responseKpi' : 'responsePlot'} key={i}>
                    <ChartCard widget={w} insight />
                  </div>
                ))}
              </div>
              <div className="row">
                {ws.boards.length > 0 ? (
                  <button className="link" onClick={() => setChoose(true)}>
                    + Ghim biểu đồ vào dashboard
                  </button>
                ) : (
                  <button className="link" onClick={() => add(null)}>
                    + Ghim thành dashboard mới
                  </button>
                )}
              </div>
            </>
          )
        )}
        {entry.trace?.length > 0 && (
          <details>
            <summary>Các bước AI đã thực hiện · {entry.trace.length}</summary>
            <div className="stack smallgap" style={{ marginTop: 8 }}>
              {entry.trace.map((step, i) => (
                <div className="source" key={i}>
                  <b>
                    {i + 1}. {step.name}
                  </b>{' '}
                  <small>· {step.ok ? 'Thành công' : 'Lỗi'}</small>
                  <p>{step.summary}</p>
                </div>
              ))}
            </div>
          </details>
        )}
        {entry.sources.length > 0 && (
          <details>
            <summary>Nguồn tham khảo · {entry.sources.length}</summary>
            <Quotes items={entry.sources} />
          </details>
        )}
      </div>
      {choose && (
        <Modal title="Ghim vào dashboard" close={() => setChoose(false)}>
          <div className="stack">
            <button className="primary" onClick={() => add(null)}>
              + Tạo dashboard mới từ kết quả này
            </button>
            {ws.boards.map((b) => (
              <button key={b.id} onClick={() => add(b)}>
                {b.title}
              </button>
            ))}
          </div>
        </Modal>
      )}
    </article>
  )
}

export function Chat() {
  const ws = useSpace(),
    { dark, update, inform } = useApp(),
    dispatch = useDispatch()
  const { provider, status } = useSelector((s) => s)
  const [busy, setBusy] = useState(false),
    [error, setErr] = useState(''),
    [pending, setPending] = useState('')
  const [progress, setProgress] = useState('')
  const [visible, setVisible] = useState(4)
  const end = useRef(null),
    sent = useRef(''),
    loc = useLocation(),
    nav = useNavigate()
  async function send(text) {
    if (busy) return
    setErr('')
    setBusy(true)
    setPending(text)
    setProgress('Đang kết nối…')
    try {
      await askStream(ws.id, { text, provider }, setProgress)
      setPending('')
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    if (loc.state?.text && sent.current !== loc.key) {
      sent.current = loc.key
      send(loc.state.text)
      nav('/chat', { replace: true, state: null })
    }
  }, [loc.key])
  useEffect(() => {
    if (ws.history.length || busy) end.current?.scrollIntoView({ block: 'end' })
  }, [ws.history.length, busy])
  const suggestions =
    ws.id === 'olist'
      ? [
          'Nói về bộ dữ liệu này',
          'GMV theo tháng năm 2017',
          'Top 5 nhóm hàng theo GMV',
          'Tạo dashboard tổng quan',
        ]
      : ws.id === 'marketing'
        ? [
            'Nói về bộ dữ liệu này',
            'Chi phí theo kênh',
            'Chi phí mỗi nhấp là gì?',
            'Tạo dashboard tổng quan',
          ]
        : ['Nói về bộ dữ liệu này', 'Tạo dashboard tổng quan', ...ws.metrics.slice(0, 2).map((m) => m.title)]
  return (
    <div className="chat">
      <div className="split">
        <h2>Trợ lý phân tích</h2>
        <div className="row">
          <RagBadge />
          <Select
            aria-label="Mô hình"
            choices={providers}
            value={provider}
            disabled={busy}
            onChange={(v) => {
              dispatch(actions.provider(v))
              api('/provider', { provider: v }).catch(() => {})
            }}
          />
          {ws.history.length > 0 && (
            <button
              disabled={busy}
              onClick={() => {
                if (confirm('Xóa lịch sử trò chuyện trong workspace này?'))
                  update('/history', undefined, 'DELETE').catch((e) => inform(e.message))
              }}
            >
              Xóa lịch sử
            </button>
          )}
        </div>
      </div>
      {provider !== 'local' && (
        <p className="hint">
          Chế độ online gửi câu hỏi, cấu trúc bảng, định nghĩa, nguồn tham khảo và ngữ cảnh gần đây cho{' '}
          {providers[provider]}.{' '}
          {!status.providers[provider] && <Link to="/settings">Cấu hình API key</Link>}
        </p>
      )}
      {!ws.history.length && !busy && (
        <div>
          <section className="hero chatHero">
            <img src={'/images/ask-' + (dark ? 'dark' : 'light') + '.webp'} alt="" />
            <div className="heroBody">
              <span className="eyebrow">{ws.name}</span>
              <h1>Bạn muốn xem gì?</h1>
              <p>
                {provider === 'local'
                  ? 'Gọi tên chỉ số, nhóm dữ liệu và kiểu biểu đồ.'
                  : 'Đặt câu hỏi về dữ liệu của bạn.'}
              </p>
            </div>
          </section>
          <div className="suggestions">
            {suggestions.map((q) => (
              <button onClick={() => send(q)} key={q}>
                {q}
              </button>
            ))}
          </div>
        </div>
      )}
      {ws.history.length > visible && (
        <button onClick={() => setVisible(visible + 4)}>Xem thêm câu hỏi trước</button>
      )}
      {ws.history.slice(-visible).map((h, i) => (
        <Conversation key={i + '-' + h.text} entry={h} />
      ))}
      {pending && (
        <div className="thread">
          <div className="bubble">{pending}</div>
          {busy && <p role="status">{progress}</p>}
        </div>
      )}
      <Notice error={error} />
      <div ref={end} style={{ height: 20 }} />
      <div className="chatBottom">
        <AskInput loading={busy} onSend={send} placeholder={'Hỏi về ' + ws.name + '…'} />
        <small>
          {provider === 'local'
            ? 'Cục bộ dùng từ khóa, tên cột và công thức đã khai báo. Chọn Gemini hoặc OpenAI cho câu hỏi phức tạp.'
            : 'Kết quả được tính từ dữ liệu trong workspace.'}
        </small>
      </div>
    </div>
  )
}

export function Knowledge() {
  const ws = useSpace(),
    { update, request, inform } = useApp()
  const [open, set] = useState(false),
    [title, setTitle] = useState(''),
    [text, setText] = useState('')
  const [results, setResults] = useState(null),
    [busy, setBusy] = useState(false),
    [error, setErr] = useState('')
  const uploadRef = useRef()
  async function add(file) {
    if (!file && (!title.trim() || !text.trim())) return
    setBusy(true)
    setErr('')
    try {
      if (file) {
        const body = new FormData()
        body.append('file', file)
        await update('/document', body)
      } else await update('/docs', { title, text })
      set(false)
      setTitle('')
      setText('')
      setResults(null)
      inform('Đã thêm tài liệu vào kho tri thức.')
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  async function search(q) {
    setBusy(true)
    setErr('')
    try {
      setResults(await request('/search?q=' + encodeURIComponent(q)))
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="stack">
      <PanelTitle
        title="Kho tri thức"
        desc="Tìm trong tài liệu, mô tả bảng và định nghĩa KPI của workspace này."
      >
        <RagBadge />
      </PanelTitle>
      <div className="box pad stack">
        <AskInput
          onSend={search}
          loading={busy}
          placeholder="Tìm một khái niệm hoặc quy tắc nghiệp vụ…"
        />
        {results &&
          (!results.length ? <p>Không tìm thấy tài liệu phù hợp.</p> : <Quotes items={results} />)}
      </div>
      {!open && <Notice error={error} />}
      <div className="split">
        <h2>Tài liệu · {ws.docs.length}</h2>
        <div className="row">
          <input
            ref={uploadRef}
            hidden
            type="file"
            accept=".md,.txt,.docx,.pdf"
            onChange={(e) => {
              if (e.target.files[0]) add(e.target.files[0])
              e.target.value = ''
            }}
          />
          <button
            onClick={() => {
              setErr('')
              set(true)
            }}
          >
            Viết ghi chú
          </button>
          <button className="primary" disabled={busy} onClick={() => uploadRef.current.click()}>
            Tải tài liệu lên
          </button>
        </div>
      </div>
      <div className="box pad">
        <p>PDF có văn bản, Word (.docx), Markdown, TXT · Tối đa 10 MB và 120.000 ký tự mỗi tệp.</p>
        {ws.docs.map((d) => (
          <div key={d.id} className="split fileRow">
            <b>{d.title}</b>
            <div className="row">
              <small>{fmt(d.size)} ký tự</small>
              <button
                className="link danger"
                onClick={async () => {
                  if (confirm('Gỡ tài liệu này khỏi kho tri thức?')) {
                    try {
                      await update('/docs/' + d.id, undefined, 'DELETE')
                      setResults(null)
                    } catch (e) {
                      inform(e.message)
                    }
                  }
                }}
              >
                Gỡ
              </button>
            </div>
          </div>
        ))}
      </div>
      {open && (
        <Modal close={() => set(false)} title="Thêm kiến thức">
          <div className="stack">
            <Field title="Tiêu đề">
              <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} />
            </Field>
            <Field title="Quy tắc, ví dụ hoặc mô tả nghiệp vụ">
              <textarea value={text} onChange={(e) => setText(e.target.value)} rows={8} />
            </Field>
            <Notice error={error} />
            <button
              className="primary"
              disabled={busy || !text.trim() || !title.trim()}
              onClick={() => add()}
            >
              Lưu ghi chú
            </button>
          </div>
        </Modal>
      )}
    </div>
  )
}

export function Settings() {
  const { status, provider } = useSelector((s) => s),
    dispatch = useDispatch(),
    { inform } = useApp()
  const [key, setKey] = useState(''),
    [p, setP] = useState('gemini'),
    [model, setModel] = useState(''),
    [persist, setPersist] = useState(true),
    [testing, setTesting] = useState(false),
    [testResult, setTestResult] = useState(null),
    [testError, setTestError] = useState('')

  useEffect(() => {
    setModel(status.models?.[p] || '')
    setTestResult(null)
    setTestError('')
  }, [p, status.models])

  async function save(k) {
    setTestError('')
    setTestResult(null)
    try {
      const payload = { provider: p, key: k, persist: !!k && persist && !!status.supports_secure_save }
      if (model.trim() && model.trim() !== (status.models?.[p] || '')) payload.model = model.trim()
      const next = await api('/key', payload)
      dispatch(actions.status(next))
      setKey('')
      dispatch(actions.provider(k ? p : 'local'))
      inform(
        k
          ? payload.persist
            ? 'Đã lưu API key mã hóa trên máy.'
            : 'Đã đặt khóa tạm thời.'
          : 'Đã xóa API key.'
      )
    } catch (e) {
      inform(e.message)
    }
  }

  async function saveModel(nextModel) {
    setTestError('')
    try {
      const next = await api('/key', { provider: p, model: nextModel.trim() })
      dispatch(actions.status(next))
      inform('Đã cập nhật model cho ' + providers[p])
    } catch (e) {
      inform(e.message)
    }
  }

  async function runTest() {
    setTesting(true)
    setTestError('')
    setTestResult(null)
    try {
      if (key.trim()) {
        const payload = {
          provider: p,
          key: key.trim(),
          persist: persist && !!status.supports_secure_save,
        }
        if (model.trim() && model.trim() !== (status.models?.[p] || '')) payload.model = model.trim()
        const next = await api('/key', payload)
        dispatch(actions.status(next))
        setKey('')
        dispatch(actions.provider(p))
      } else if (model.trim() !== (status.models?.[p] || '')) {
        const next = await api('/key', { provider: p, model: model.trim() })
        dispatch(actions.status(next))
      }
      const res = await api('/key/test', { provider: p })
      setTestResult(res)
      if (res.model) setModel(res.model)
      dispatch(actions.status(await api('/status')))
      inform('Kết nối ' + providers[p] + ' thành công (' + res.model + ')')
    } catch (e) {
      setTestError(e.message)
    } finally {
      setTesting(false)
    }
  }

  return (
    <div className="stack settings">
      <PanelTitle title="Cài đặt" desc="Phiên bản cục bộ cho một người dùng." />
      <section className="box pad stack">
        <h2>Trợ lý phân tích</h2>
        <Field title="Chế độ hiện tại">
          <Select
            value={provider}
            choices={providers}
            onChange={(v) => {
              dispatch(actions.provider(v))
              api('/provider', { provider: v }).catch(() => {})
            }}
          />
        </Field>
        <p>
          Cục bộ dùng quy tắc và từ đồng nghĩa đã khai báo. Với Gemini hoặc OpenAI, trợ lý sử dụng công
          cụ truy vấn DuckDB thật (Function Calling) để đọc số liệu, trả lời tự nhiên và dựng dashboard
          khi bạn yêu cầu.
        </p>
        <div className="split">
          <h3>API key &amp; Model</h3>
          <div className="row">
            {['gemini', 'openai'].map((k) => (
              <small key={k}>
                {providers[k]} ·{' '}
                {status.providers[k]
                  ? status.persisted?.[k]
                    ? 'Đã lưu mã hóa'
                    : 'Có khóa tạm'
                  : 'Chưa có khóa'}
                {status.models?.[k] ? ` (${status.models[k]})` : ''}
              </small>
            ))}
          </div>
        </div>
        <div className="row">
          <Select
            aria-label="Nhà cung cấp"
            value={p}
            onChange={(v) => {
              setP(v)
              setKey('')
            }}
            choices={{ gemini: 'Gemini', openai: 'OpenAI' }}
          />
          <input
            type="password"
            autoComplete="off"
            value={key}
            onChange={(e) => setKey(e.target.value)}
            placeholder="Dán API key vào đây"
          />
          <button disabled={!key.trim() || testing} className="primary" onClick={() => save(key)}>
            Lưu &amp; sử dụng
          </button>
          <button disabled={testing || (!key.trim() && !status.providers[p])} onClick={runTest}>
            {testing ? 'Đang kiểm tra…' : 'Kiểm tra kết nối'}
          </button>
          <button disabled={testing} onClick={() => save('')}>
            Xóa khóa
          </button>
        </div>
        {status.supports_secure_save && (
          <label className="row">
            <input
              type="checkbox"
              checked={persist}
              onChange={(e) => setPersist(e.target.checked)}
            />
            Lưu API key mã hóa bằng Windows DPAPI (không bị mất khi tắt/bật lại Start-Forma.bat)
          </label>
        )}
        <div className="row">
          <input
            aria-label="Tên model"
            value={model}
            onChange={(e) => setModel(e.target.value)}
            placeholder={p === 'gemini' ? 'gemini-2.5-flash' : 'gpt-4.1-mini'}
            list="ai-model-options"
          />
          <datalist id="ai-model-options">
            {(
              testResult?.available_models?.length
                ? testResult.available_models
                : p === 'gemini'
                  ? ['gemini-2.5-flash', 'gemini-2.5-flash-lite', 'gemini-2.0-flash', 'gemini-flash-latest']
                  : ['gpt-4.1-mini', 'gpt-4o-mini', 'gpt-4.1']
            ).map((m) => (
              <option value={m} key={m} />
            ))}
          </datalist>
          <button disabled={testing} onClick={() => saveModel(model)}>
            Đổi model
          </button>
          <small>Để trống để dùng mặc định ({p === 'gemini' ? 'gemini-2.5-flash' : 'gpt-4.1-mini'}).</small>
        </div>
        {testResult && (
          <p className="aiNote">
            Kết nối {providers[p]} thành công · Đang dùng model <b>{testResult.model}</b>
            {testResult.available_models?.length
              ? ` · Tìm thấy ${testResult.available_models.length} model khả dụng trong ô chọn model.`
              : '.'}
          </p>
        )}
        <Notice error={testError} />
        <p>
          Khóa tạm dùng cho tất cả workspace trên máy chủ này, mất khi dừng máy chủ. Cũng có thể dùng
          biến môi trường GEMINI_API_KEY, OPENAI_API_KEY, GEMINI_MODEL hoặc OPENAI_MODEL.
        </p>
      </section>
      <section className="box pad stack">
        <div className="split">
          <h2>Tìm kiếm tài liệu</h2>
          <RagBadge />
        </div>
        <p>
          SQLite FTS5 và BM25 kết hợp vector từ paraphrase-multilingual-MiniLM-L12-v2 khi mô hình có sẵn
          trên máy. Chỉ tìm trong workspace đang chọn.
        </p>
      </section>
      <section className="box pad stack">
        <h2>Cơ sở dữ liệu</h2>
        <p>
          DuckDB lưu từng bảng phân tích trên máy. Dùng tài khoản chỉ đọc và khai báo FORMA_MYSQL_URL
          hoặc FORMA_POSTGRESQL_URL trước khi chạy để nhập bản sao từ máy chủ.
        </p>
        <Link to="/data">Quản lý nguồn dữ liệu →</Link>
      </section>
    </div>
  )
}
