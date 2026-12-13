import React, { useState, useEffect, createContext, useContext } from 'react'
import { createPortal } from 'react-dom'
import { X, ArrowUp } from 'lucide-react'
import { useSelector } from 'react-redux'
import { allFields } from './store'

export const Context = createContext(null)
export const useApp = () => useContext(Context)
export const useSpace = () => useSelector((s) => s.current)
export function Modal({ title, children, close, wide = false }) {
  useEffect(() => {
    function escape(e) {
      if (e.key === 'Escape') close()
    }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [close])
  return createPortal(
    <div
      className="backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close()
      }}
    >
      <section
        role="dialog"
        aria-label={title}
        aria-modal="true"
        className={'modal ' + (wide ? 'wide' : '')}
      >
        <div className="split modalhead">
          <h2>{title}</h2>
          <button aria-label="Đóng" className="icon" onClick={close}>
            <X size={19} />
          </button>
        </div>
        {children}
      </section>
    </div>,
    document.body
  )
}
export function Field({ title, children, span }) {
  return (
    <label className={span ? 'span' : ''}>
      <span>{title}</span>
      {children}
    </label>
  )
}
export function Select({ value, onChange, choices, placeholder, ...rest }) {
  return (
    <select value={value || ''} onChange={(e) => onChange(e.target.value)} {...rest}>
      {placeholder && <option value="">{placeholder}</option>}
      {Object.entries(choices).map(([k, v]) => (
        <option value={k} key={k}>
          {v}
        </option>
      ))}
    </select>
  )
}
export function ColumnSelect({
  test = () => true,
  value,
  onChange,
  placeholder = 'Chọn cột',
  ...rest
}) {
  const ws = useSpace()
  return (
    <select value={value || ''} onChange={(e) => onChange(e.target.value)} {...rest}>
      <option value="">{placeholder}</option>
      {ws.tables.map((t) => (
        <optgroup key={t.id} label={t.name}>
          {t.columns.filter(test).map((c) => (
            <option key={c.id} value={c.id}>
              {c.name} · {t.name}
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  )
}
export function FilterList({ filters = [], onChange, max = 5 }) {
  const ws = useSpace(),
    cols = allFields(ws)
  return (
    <div className="stack smallgap">
      {filters.map((f, i) => {
        const c = cols.find((c) => c.id === f.field)
        const update = (patch) => onChange(filters.map((a, j) => (i === j ? { ...a, ...patch } : a)))
        const noVal = ['is_null', 'not_null'].includes(f.op)
        const multiVal = ['in', 'not_in', 'contains'].includes(f.op)
        return (
          <div className="filter" key={i}>
            <ColumnSelect value={f.field} onChange={(field) => update({ field, value: '' })} />
            <Select
              value={f.op}
              choices={{
                eq: 'Bằng',
                ne: 'Khác',
                in: 'Thuộc danh sách',
                not_in: 'Ngoài danh sách',
                contains: 'Chứa chữ',
                gte: 'Từ (≥)',
                lte: 'Đến (≤)',
                gt: 'Lớn hơn',
                lt: 'Nhỏ hơn',
                is_null: 'Đang trống',
                not_null: 'Không trống',
              }}
              onChange={(op) => update({ op, value: ['is_null', 'not_null'].includes(op) ? '' : f.value })}
            />
            <input
              type={!multiVal && !noVal && c?.kind === 'date' ? 'date' : !multiVal && !noVal && c?.kind === 'number' ? 'number' : 'text'}
              disabled={noVal}
              placeholder={
                noVal
                  ? 'Không cần nhập'
                  : ['in', 'not_in'].includes(f.op)
                    ? 'Cách nhau bằng dấu phẩy'
                    : 'Giá trị'
              }
              value={noVal ? '' : f.value}
              onChange={(e) => update({ value: e.target.value })}
            />
            <button
              type="button"
              className="icon"
              aria-label="Bỏ điều kiện"
              onClick={() => onChange(filters.filter((_, j) => i !== j))}
            >
              <X size={16} />
            </button>
          </div>
        )
      })}
      {filters.length < max && (
        <button
          className="link"
          type="button"
          disabled={!cols.length}
          onClick={() =>
            onChange([
              ...filters,
              { field: cols.find((c) => c.kind === 'date')?.id || cols[0]?.id, op: 'eq', value: '' },
            ])
          }
        >
          + Thêm điều kiện
        </button>
      )}
    </div>
  )
}
export function AskInput({ onSend, loading = false, placeholder = 'Đặt câu hỏi về dữ liệu…' }) {
  const [text, set] = useState('')
  return (
    <form
      className="askinput"
      onSubmit={(e) => {
        e.preventDefault()
        if (text.trim() && !loading) {
          onSend(text.trim())
          set('')
        }
      }}
    >
      <input
        aria-label="Câu hỏi"
        value={text}
        disabled={loading}
        onChange={(e) => set(e.target.value)}
        maxLength={1600}
        placeholder={placeholder}
      />
      <button aria-label="Gửi" className="primary" disabled={loading}>
        {loading ? '…' : <ArrowUp size={19} />}
      </button>
    </form>
  )
}
export function Notice({ error }) {
  return error ? <p className="error">{error}</p> : null
}
export function PanelTitle({ title, desc, children }) {
  return (
    <div className="split panelTitle">
      <div>
        <h1>{title}</h1>
        {desc && <p>{desc}</p>}
      </div>
      <div className="row">{children}</div>
    </div>
  )
}
export function Blank({ title, desc, img = 'feature-editor', children }) {
  return (
    <div className="blank box">
      <img src={'/images/' + img + '.webp'} alt="" />
      <h2>{title}</h2>
      <p>{desc}</p>
      {children}
    </div>
  )
}
