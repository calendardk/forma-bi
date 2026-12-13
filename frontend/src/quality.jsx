import React, { useState, useEffect } from 'react'
import { Modal, Notice, Select, useApp } from './common'
import { fmt, kinds } from './store'

const ROLE_LABELS = {
  '': 'Tự nhận diện',
  identifier: 'Mã nhận diện',
  date: 'Thời gian',
  category: 'Phân nhóm',
  calendar: 'Kỳ lịch (năm/tháng)',
  amount: 'Giá trị (cộng được)',
  quantity: 'Số lượng (cộng được)',
  average: 'Đo lường (lấy TB)',
  rate: 'Tỷ lệ (%)',
  snapshot: 'Đơn giá / Số dư',
  unknown: 'Chưa rõ cách tính',
}

export function QualityBadge({ quality, compact = false }) {
  if (!quality) return null
  const map = {
    ready: { cls: 'qBadge ready', label: compact ? 'Sẵn sàng' : `Sẵn sàng · ${quality.score}/100` },
    needs_cleaning: {
      cls: 'qBadge warn',
      label: compact ? 'Cần tối ưu' : `Cần tối ưu nhẹ · ${quality.score}/100`,
    },
    blocked: {
      cls: 'qBadge bad',
      label: compact ? 'Cần sửa file' : `Cần chỉnh file gốc · ${quality.score}/100`,
    },
  }
  const info = map[quality.status] || map.ready
  return <span className={info.cls}>{info.label}</span>
}

export function DataGuideModal({ close }) {
  return (
    <Modal title="Hướng dẫn chuẩn bị dữ liệu đạt chuẩn" close={close} wide>
      <div className="stack guideModal">
        <p>
          Để hệ thống hiểu đúng dữ liệu và tránh tính sai số, bạn chỉ cần đảm bảo{' '}
          <b>4 điều kiện cấu trúc cơ bản</b> dưới đây. Các lỗi nhỏ về định dạng số, ngày, khoảng trắng hay
          tên khóa lệch nhau giữa nhiều CSV sẽ do <b>hệ thống tự phát hiện và hỗ trợ tối ưu</b>.
        </p>

        <section className="box pad stack smallgap">
          <h3>1. Điều kiện bắt buộc trước khi tải lên</h3>
          <ul className="guideList">
            <li>
              <b>Bảng phẳng, 1 dòng tiêu đề duy nhất:</b> Dòng đầu là tên cột rõ ràng, mỗi dòng bên dưới
              là 1 bản ghi (1 đơn hàng, 1 mặt hàng, 1 giao dịch…). Không gộp ô (merge cells) nhiều tầng
              và không dùng bảng ma trận/pivot có cột trải ngang theo T1…T12.
            </li>
            <li>
              <b>Mỗi file hoặc mỗi sheet chỉ chứa 1 bảng:</b> Không trộn nhiều bảng rời nhau trên cùng 1
              sheet Excel. Tách thành từng sheet hoặc từng file CSV riêng.
            </li>
            <li>
              <b>Mỗi cột giữ 1 ý nghĩa thống nhất:</b> Không ghi lẫn số tiền với ghi chú tự do trong cùng
              1 cột, và <b>không dùng màu tô Excel để đánh dấu trạng thái</b> (hãy thêm một cột chữ như{' '}
              <code>Trạng thái</code>).
            </li>
            <li>
              <b>Khi tải nhiều file CSV / nhiều sheet:</b> Muốn nối thông tin giữa các bảng thì cần ít
              nhất 1 cột mã chung (vd: <code>ma_don</code>, <code>customer_id</code>). Bảng danh mục
              (khách hàng, sản phẩm…) nên đảm bảo mỗi mã chỉ có 1 dòng. Nếu có nhiều file chia theo tháng
              muốn gộp chung, hãy giữ tên cột giống nhau.
            </li>
          </ul>
        </section>

        <div className="guideCompare">
          <section className="box pad stack smallgap">
            <div className="split">
              <h3>Bảng đạt chuẩn</h3>
              <span className="qBadge ready">Nên dùng</span>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>Ngày</th>
                    <th>Mã đơn</th>
                    <th>Khu vực</th>
                    <th>Thành tiền</th>
                    <th>Trạng thái</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>2025-03-01</td>
                    <td>DH001</td>
                    <td>Hà Nội</td>
                    <td>1.250.000</td>
                    <td>Đã giao</td>
                  </tr>
                  <tr>
                    <td>2025-03-02</td>
                    <td>DH002</td>
                    <td>Đà Nẵng</td>
                    <td>890.000</td>
                    <td>Đã hủy</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <small>1 dòng tiêu đề, mỗi dòng là 1 đơn, không có dòng tổng cộng ở cuối.</small>
          </section>

          <section className="box pad stack smallgap">
            <div className="split">
              <h3>Bảng dễ lỗi cấu trúc</h3>
              <span className="qBadge bad">Cần chỉnh lại</span>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>BÁO CÁO QUÝ 1</th>
                    <th>Unnamed: 1</th>
                    <th>T1/2025</th>
                    <th>T2/2025</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Khu vực</td>
                    <td>Ghi chú</td>
                    <td>Doanh số</td>
                    <td>Doanh số</td>
                  </tr>
                  <tr>
                    <td>Hà Nội</td>
                    <td>(tô đỏ = hủy)</td>
                    <td>12 tr</td>
                    <td>15 tr</td>
                  </tr>
                  <tr>
                    <td>
                      <b>Tổng cộng</b>
                    </td>
                    <td></td>
                    <td>
                      <b>12 tr</b>
                    </td>
                    <td>
                      <b>15 tr</b>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <small>Tiêu đề nhiều tầng, bảng ngang theo tháng, trạng thái bằng màu tô, lẫn dòng Tổng cộng.</small>
          </section>
        </div>

        <section className="box pad stack smallgap">
          <h3>2. Những việc bạn KHÔNG cần tự làm (Hệ thống sẽ xử lý giúp)</h3>
          <ul className="guideList">
            <li>
              Tự phát hiện &amp; chuẩn hóa số có ký hiệu tiền tệ (<code>đ</code>, <code>₫</code>,{' '}
              <code>$</code>), dấu phẩy hàng nghìn, ký hiệu <code>%</code>.
            </li>
            <li>
              Tự nhận diện và chuyển <code>N/A</code>, <code>null</code>, <code>-</code> thành ô trống,
              cắt khoảng trắng thừa, gom nhóm sai khác hoa/thường và bỏ dòng <code>Tổng cộng</code> /
              dòng trùng lặp.
            </li>
            <li>
              Tự dò liên kết giữa nhiều file CSV bằng <b>tỷ lệ khớp giá trị thực tế</b> — không cần đặt
              tên cột khóa giống hệt nhau, tự đồng bộ kiểu chuỗi/số cho cột khóa khi bạn xác nhận.
            </li>
          </ul>
        </section>

        <div className="split">
          <small>Giới hạn mỗi lần tải: 80 MB · tối đa 500.000 dòng &amp; 180 cột mỗi bảng · 24 bảng/workspace.</small>
          <button className="primary" onClick={close}>
            Đã hiểu
          </button>
        </div>
      </div>
    </Modal>
  )
}

export function QualityPanel({ table, onOpenAnalysis, onDeleteTable }) {
  const { update, inform } = useApp()
  const q = table.quality || { status: 'ready', score: 100, summary: 'Bảng sẵn sàng phân tích.', issues: [] }
  const suggested = q.suggested_recipe
  const currentRecipe = table.recipe || null

  const [recipe, setRecipe] = useState(
    () =>
      currentRecipe ||
      suggested || {
        drop_empty_rows: false,
        drop_total_rows: false,
        deduplicate: false,
        deduplicate_key: '',
        normalize_na: false,
        trim_text: false,
        unify_case: [],
        drop_empty_columns: false,
        cast_columns: {},
      }
  )
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [editingCol, setEditingCol] = useState('')
  const [colRole, setColRole] = useState('')
  const [colDesc, setColDesc] = useState('')

  useEffect(() => {
    setRecipe(
      table.recipe ||
        table.quality?.suggested_recipe || {
          drop_empty_rows: false,
          drop_total_rows: false,
          deduplicate: false,
          deduplicate_key: '',
          normalize_na: false,
          trim_text: false,
          unify_case: [],
          drop_empty_columns: false,
          cast_columns: {},
        }
    )
    setError('')
    setEditingCol('')
  }, [table.id, table.rows, table.recipe])

  async function apply(nextRecipe, message) {
    setBusy(true)
    setError('')
    try {
      await update('/tables/' + table.id + '/clean', nextRecipe)
      inform(message)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function castColumn(cid, kind) {
    const next = {
      ...recipe,
      normalize_na: kind !== 'category' ? true : recipe.normalize_na,
      cast_columns: { ...(recipe.cast_columns || {}), [cid]: kind },
    }
    setRecipe(next)
    await apply(next, 'Đã cập nhật kiểu cột')
  }

  async function saveColumnMeta(cid) {
    setBusy(true)
    setError('')
    try {
      await update('/tables/' + table.id + '/columns', {
        column_id: cid,
        role: colRole,
        description: colDesc,
      })
      setEditingCol('')
      inform('Đã lưu mô tả và vai trò cột')
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const errors = q.issues.filter((i) => i.severity === 'error')
  const warnings = q.issues.filter((i) => i.severity === 'warning')
  const infos = q.issues.filter((i) => i.severity === 'info')

  return (
    <div className="stack">
      <div className={'qualityBanner ' + q.status}>
        <div className="split">
          <div className="stack smallgap">
            <div className="row">
              <QualityBadge quality={q} />
              <small>
                {fmt(table.rows)} dòng · {table.columns.length} cột · trống {q.missing_rate ?? 0}%
                {q.duplicate_rows ? ` · ${fmt(q.duplicate_rows)} dòng trùng` : ''}
              </small>
            </div>
            <p>{q.summary}</p>
          </div>
          <div className="row">
            {suggested && (
              <button
                className="primary"
                disabled={busy}
                onClick={() => apply(suggested, 'Đã tự động tối ưu bảng ' + table.name)}
              >
                {busy ? 'Đang xử lý…' : 'Tự động tối ưu'}
              </button>
            )}
            {currentRecipe && (
              <button
                disabled={busy}
                onClick={() =>
                  apply(
                    {
                      drop_empty_rows: false,
                      drop_total_rows: false,
                      deduplicate: false,
                      deduplicate_key: '',
                      normalize_na: false,
                      trim_text: false,
                      unify_case: [],
                      drop_empty_columns: false,
                      cast_columns: {},
                    },
                    'Đã khôi phục dữ liệu gốc cho bảng ' + table.name
                  )
                }
              >
                Khôi phục gốc
              </button>
            )}
            {q.status === 'ready' && (
              <button className="primary" onClick={onOpenAnalysis}>
                Phân tích bảng
              </button>
            )}
            {q.status === 'blocked' && onDeleteTable && (
              <button className="danger" disabled={busy} onClick={onDeleteTable}>
                Gỡ bảng này
              </button>
            )}
          </div>
        </div>
      </div>

      <Notice error={error} />

      {errors.length > 0 && (
        <div className="stack smallgap">
          <h3>Cần chỉnh ở file gốc ({errors.length})</h3>
          {errors.map((issue, idx) => (
            <div className="issueCard error" key={idx}>
              <b>{issue.title}</b>
              <p>{issue.detail}</p>
            </div>
          ))}
        </div>
      )}

      {warnings.length > 0 && (
        <div className="stack smallgap">
          <h3>Điểm hệ thống có thể tự làm sạch ({warnings.length})</h3>
          {warnings.map((issue, idx) => (
            <div className="issueCard warn" key={idx}>
              <div className="split">
                <b>{issue.title}</b>
                {issue.fixable && <small className="qBadge warn">Tự xử lý được</small>}
              </div>
              <p>{issue.detail}</p>
            </div>
          ))}
        </div>
      )}

      {infos.length > 0 && (
        <div className="stack smallgap">
          <h3>Lưu ý nghiệp vụ ({infos.length})</h3>
          {infos.map((issue, idx) => (
            <div className="issueCard info" key={idx}>
              <b>{issue.title}</b>
              <p>{issue.detail}</p>
            </div>
          ))}
        </div>
      )}

      <details open={q.status === 'needs_cleaning'}>
        <summary>Tùy chỉnh quy tắc làm sạch dữ liệu</summary>
        <div className="stack smallgap" style={{ marginTop: 12 }}>
          <div className="cleanGrid">
            <label className="row">
              <input
                type="checkbox"
                checked={!!recipe.normalize_na}
                onChange={(e) => setRecipe({ ...recipe, normalize_na: e.target.checked })}
              />
              Chuẩn hóa 'N/A', 'null', '-' thành ô trống
            </label>
            <label className="row">
              <input
                type="checkbox"
                checked={!!recipe.trim_text}
                onChange={(e) => setRecipe({ ...recipe, trim_text: e.target.checked })}
              />
              Cắt khoảng trắng thừa ở cột văn bản
            </label>
            <label className="row">
              <input
                type="checkbox"
                checked={!!recipe.drop_total_rows}
                onChange={(e) => setRecipe({ ...recipe, drop_total_rows: e.target.checked })}
              />
              Loại bỏ dòng Tổng cộng / Total ở cuối bảng
            </label>
            <label className="row">
              <input
                type="checkbox"
                checked={!!recipe.drop_empty_rows}
                onChange={(e) => setRecipe({ ...recipe, drop_empty_rows: e.target.checked })}
              />
              Loại bỏ dòng trống hoàn toàn
            </label>
            <label className="row">
              <input
                type="checkbox"
                checked={!!recipe.deduplicate}
                onChange={(e) => setRecipe({ ...recipe, deduplicate: e.target.checked })}
              />
              Xóa dòng trùng lặp hoàn toàn
            </label>
            <label className="row">
              <input
                type="checkbox"
                checked={!!recipe.drop_empty_columns}
                onChange={(e) => setRecipe({ ...recipe, drop_empty_columns: e.target.checked })}
              />
              Ẩn các cột trống hoàn toàn
            </label>
          </div>
          <div className="row">
            <button
              disabled={busy}
              onClick={() => apply(recipe, 'Đã áp dụng quy tắc làm sạch cho bảng ' + table.name)}
            >
              {busy ? 'Đang áp dụng…' : 'Áp dụng quy tắc đã chọn'}
            </button>
            <small>Dữ liệu gốc vẫn được giữ nguyên để khôi phục bất cứ lúc nào.</small>
          </div>
        </div>
      </details>

      <details>
        <summary>Chỉnh kiểu dữ liệu &amp; giải thích ngữ nghĩa cho {table.columns.length} cột</summary>
        <div className="scroll" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>Cột</th>
                <th>Kiểu dữ liệu</th>
                <th>Mẫu / Thống kê</th>
                <th>Vai trò &amp; Mô tả</th>
              </tr>
            </thead>
            <tbody>
              {table.columns.map((c) => {
                const isEdit = editingCol === c.id
                return (
                  <tr key={c.id}>
                    <td>
                      <b>{c.name}</b>
                      <small style={{ display: 'block' }}>
                        {fmt(c.distinct)} khác nhau · {fmt(c.missing)} trống
                      </small>
                    </td>
                    <td>
                      <Select
                        disabled={busy}
                        value={c.kind}
                        choices={kinds}
                        onChange={(kind) => castColumn(c.id, kind)}
                      />
                    </td>
                    <td>
                      {c.kind === 'date' && c.start ? (
                        <small>
                          {c.start} → {c.end}
                        </small>
                      ) : c.kind === 'number' && c.min != null ? (
                        <small>
                          {fmt(c.min)} → {fmt(c.max)}
                          {c.negatives ? ` (${fmt(c.negatives)} âm)` : ''}
                        </small>
                      ) : c.top_values?.length ? (
                        <small>
                          {c.top_values
                            .slice(0, 3)
                            .map((v) => v.value)
                            .join(', ')}
                        </small>
                      ) : (
                        <small>—</small>
                      )}
                    </td>
                    <td>
                      {isEdit ? (
                        <div className="stack smallgap">
                          <Select value={colRole} choices={ROLE_LABELS} onChange={setColRole} />
                          <input
                            placeholder="Giải thích ngắn để AI hiểu đúng cột này"
                            value={colDesc}
                            maxLength={400}
                            onChange={(e) => setColDesc(e.target.value)}
                          />
                          <div className="row">
                            <button
                              className="primary"
                              disabled={busy}
                              onClick={() => saveColumnMeta(c.id)}
                            >
                              Lưu
                            </button>
                            <button disabled={busy} onClick={() => setEditingCol('')}>
                              Hủy
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div className="split">
                          <div>
                            <small style={{ display: 'block' }}>
                              {ROLE_LABELS[c.role || ''] || c.role}
                            </small>
                            {c.description && <small>{c.description}</small>}
                          </div>
                          <button
                            className="link"
                            onClick={() => {
                              setEditingCol(c.id)
                              setColRole(c.role || '')
                              setColDesc(c.description || '')
                            }}
                          >
                            Sửa
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  )
}
