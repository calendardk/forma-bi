import React, { useEffect, useState, useCallback, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import { Provider, useSelector, useDispatch } from 'react-redux'
import {
  HashRouter,
  Routes,
  Route,
  NavLink,
  useNavigate,
  useLocation,
  Navigate,
} from 'react-router-dom'
import { Menu, ChevronsUpDown, Plus, PanelLeftClose } from 'lucide-react'
import { Context, Modal, Field, Notice } from './common'
import { store, api, actions, coverImg, covers, coverNames, freshBoard } from './store'
import { Overview, Boards, Editor } from './dashboard'
import { Sources, Model, Metrics } from './data'
import { Chat, Knowledge, Settings } from './assistant'
import '@fontsource/be-vietnam-pro/400.css'
import '@fontsource/be-vietnam-pro/500.css'
import '@fontsource/be-vietnam-pro/600.css'
import '@fontsource/be-vietnam-pro/700.css'
import 'react-grid-layout/css/styles.css'
import 'react-resizable/css/styles.css'
import './style.css'

const navigation = [
  ['/', 'Tổng quan'],
  ['/boards', 'Dashboard'],
  ['/chat', 'Trợ lý AI'],
  ['/data', 'Nguồn dữ liệu'],
  ['/model', 'Mô hình dữ liệu'],
  ['/metrics', 'Chỉ số'],
  ['/knowledge', 'Kho tri thức'],
  ['/settings', 'Cài đặt'],
]
function Switcher({ close, switchTo }) {
  const { spaces, current } = useSelector((s) => s)
  const [add, setAdd] = useState(false),
    [name, setName] = useState(''),
    [cover, setCover] = useState('digital')
  const [error, setError] = useState('')
  async function create(e) {
    e.preventDefault()
    try {
      const ws = await api('/spaces', { name, cover })
      await switchTo(ws.id, true)
      close()
    } catch (e) {
      setError(e.message)
    }
  }
  return (
    <Modal title={add ? 'Tạo workspace' : 'Không gian làm việc'} close={close}>
      {add ? (
        <form className="stack" onSubmit={create}>
          <Field title="Tên workspace">
            <input
              autoFocus
              required
              maxLength={70}
              placeholder="Ví dụ · Kinh doanh miền Bắc"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <div className="covergrid">
            {covers.map((c, i) => (
              <button
                type="button"
                key={c}
                onClick={() => setCover(c)}
                className={cover === c ? 'chosen' : ''}
              >
                <img src={coverImg(c)} />
                {coverNames[i]}
              </button>
            ))}
          </div>
          <Notice error={error} />
          <button className="primary" disabled={!name.trim()}>
            Tạo và nhập dữ liệu
          </button>
        </form>
      ) : (
        <div className="stack">
          {spaces.map((w) => (
            <button
              key={w.id}
              className={'spacepick ' + (w.id === current.id ? 'chosen' : '')}
              onClick={() => {
                switchTo(w.id)
                close()
              }}
            >
              <img src={coverImg(w.cover)} />
              <div>
                <b>{w.name}</b>
                <p>
                  {w.tables} bảng · {w.boards} dashboard
                </p>
              </div>
            </button>
          ))}
          <button className="primary" onClick={() => setAdd(true)}>
            Tạo workspace mới
          </button>
        </div>
      )}
    </Modal>
  )
}

function App() {
  const ws = useSelector((s) => s.current),
    theme = useSelector((s) => s.theme),
    status = useSelector((s) => s.status)
  const dispatch = useDispatch(),
    nav = useNavigate(),
    location = useLocation()
  const [err, setErr] = useState(''),
    [toast, setToast] = useState(''),
    [show, setShow] = useState(false)
  const [compact, setCompact] = useState(false),
    [mobile, setMobile] = useState(false),
    [dark, setDark] = useState(false)
  const timer = useRef(null),
    dirty = useRef(false)
  const inform = useCallback((text) => {
    setToast(text)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setToast(''), 4600)
  }, [])
  useEffect(() => {
    localStorage.theme = theme
    const pref = matchMedia('(prefers-color-scheme: dark)')
    const update = () => {
      const d = theme === 'dark' || (theme === 'auto' && pref.matches)
      document.documentElement.dataset.theme = d ? 'dark' : 'light'
      setDark(d)
    }
    update()
    pref.addEventListener('change', update)
    return () => pref.removeEventListener('change', update)
  }, [theme])
  const refreshStatus = useCallback(
    async (syncProvider = false) => {
      const st = await api('/status')
      dispatch(actions.status(st))
      if (syncProvider && st.active_provider) dispatch(actions.provider(st.active_provider))
      return st
    },
    [dispatch]
  )
  useEffect(() => {
    let active = true
    async function init() {
      try {
        const list = await api('/spaces')
        dispatch(actions.listed(list))
        const first =
          list.find((w) => w.id === localStorage.workspace) ||
          list.find((w) => w.id === 'olist') ||
          list[0]
        const initial = first
          ? await api('/spaces/' + first.id)
          : await api('/spaces', { name: 'Workspace đầu tiên', cover: 'digital' })
        if (active) dispatch(actions.loaded(initial))
      } catch (e) {
        setErr(e.message)
      }
    }
    init()
    refreshStatus(true).catch(() => {})
    return () => {
      active = false
    }
  }, [])
  useEffect(() => {
    if (status.rag === 'loading') {
      const id = setInterval(() => refreshStatus().catch(() => {}), 3000)
      return () => clearInterval(id)
    }
  }, [status.rag])
  useEffect(() => {
    setMobile(false)
    window.scrollTo(0, 0)
  }, [location.pathname])
  function canLeave() {
    return !dirty.current || confirm('Dashboard có thay đổi chưa lưu. Bỏ thay đổi và rời trang?')
  }
  async function switchTo(id, create) {
    if (!canLeave()) return
    try {
      const next = await api('/spaces/' + id)
      localStorage.workspace = id
      dirty.current = false
      nav(create ? '/data' : '/')
      dispatch(actions.loaded(next))
    } catch (e) {
      inform(e.message)
    }
  }
  const request = useCallback(
    (path, body, method) => api('/spaces/' + ws.id + path, body, method),
    [ws?.id]
  )
  const update = useCallback(
    async (path, body, method) => {
      const next = await request(path, body, method)
      if (store.getState().current.id === next.id) dispatch(actions.loaded(next))
      return next
    },
    [request]
  )
  if (!ws)
    return (
      <div className="loading">
        <h1>
          Forma <span>BI</span>
        </h1>
        <p>{err || 'Đang mở dữ liệu…'}</p>
        {err && <button onClick={() => window.location.reload()}>Thử lại</button>}
      </div>
    )
  const page = location.pathname.startsWith('/edit')
    ? 'Trình sửa'
    : navigation.find((n) => n[0] === location.pathname)?.[1]
  const newBoard = () => {
    if (canLeave()) nav('/edit/new', { state: { board: freshBoard() } })
  }
  return (
    <Context.Provider
      value={{
        request,
        update,
        inform,
        dark,
        refreshStatus,
        dirty,
        newBoard,
        openSpaces: () => setShow(true),
      }}
    >
      <div className={'shell ' + (compact ? 'compact ' : '') + (mobile ? 'mobile' : '')}>
        {mobile && <div className="scrim" onClick={() => setMobile(false)} />}
        <aside>
          <div className="brandrow">
            <div className="brand">
              Forma <span>BI</span>
            </div>
            <button
              className="icon"
              onClick={() => {
                setCompact(true)
                setMobile(false)
              }}
              title="Thu gọn"
            >
              <PanelLeftClose size={17} />
            </button>
          </div>
          <button className="workspace" onClick={() => setShow(true)}>
            <img src={coverImg(ws.cover)} />
            <span>{ws.name}</span>
            <ChevronsUpDown size={15} />
          </button>
          <nav>
            {navigation.map(([url, label], i) => (
              <React.Fragment key={url}>
                {[0, 3, 7].includes(i) && (
                  <div className="navtitle">
                    {i === 0 ? 'Không gian' : i === 3 ? 'Dữ liệu' : 'Hệ thống'}
                  </div>
                )}
                <NavLink
                  to={url}
                  end
                  onClick={(e) => {
                    if (!canLeave()) e.preventDefault()
                  }}
                >
                  {label}
                  {url === '/boards' && <small>{ws.boards.length}</small>}
                  {url === '/chat' && <span className="aidot" />}
                </NavLink>
              </React.Fragment>
            ))}
          </nav>
          <div className="sidefoot">
            <div className="theme">
              {[
                ['light', 'Sáng'],
                ['dark', 'Tối'],
                ['auto', 'Hệ thống'],
              ].map(([id, label]) => (
                <button
                  className={theme === id ? 'active' : ''}
                  key={id}
                  onClick={() => dispatch(actions.theme(id))}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
        </aside>
        <div className="content">
          <header>
            <div className="row trail">
              <button
                className="icon menu"
                title="Menu"
                onClick={() => {
                  setCompact(false)
                  setMobile(true)
                }}
              >
                <Menu size={19} />
              </button>
              <button className="crumb" onClick={() => setShow(true)}>
                {ws.name}
              </button>
              <span>/</span>
              <b>{page}</b>
            </div>
            <div className="row actions">
              {page !== 'Trình sửa' && (
                <>
                  <button
                    className="importbtn"
                    onClick={() => nav('/data', { state: { upload: true } })}
                  >
                    Nhập dữ liệu
                  </button>
                  <button className="primary" onClick={newBoard}>
                    <Plus size={16} /> Tạo dashboard
                  </button>
                </>
              )}
            </div>
          </header>
          <main key={ws.id}>
            <Routes>
              <Route path="/" element={<Overview />} />
              <Route path="/boards" element={<Boards />} />
              <Route path="/edit/:id" element={<Editor key={location.key} />} />
              <Route path="/data" element={<Sources />} />
              <Route path="/model" element={<Model />} />
              <Route path="/metrics" element={<Metrics />} />
              <Route path="/chat" element={<Chat />} />
              <Route path="/knowledge" element={<Knowledge />} />
              <Route path="/settings" element={<Settings />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </main>
        </div>
      </div>
      {show && <Switcher close={() => setShow(false)} switchTo={switchTo} />}
      {toast && (
        <div className="toast" role="status">
          {toast}
        </div>
      )}
    </Context.Provider>
  )
}
createRoot(document.getElementById('root')).render(
  <Provider store={store}>
    <HashRouter>
      <App />
    </HashRouter>
  </Provider>
)
