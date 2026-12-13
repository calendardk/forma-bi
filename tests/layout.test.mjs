import test from 'node:test'
import assert from 'node:assert/strict'
import { pixelLayout, fitRect, saveRect } from '../frontend/src/layout.js'

const item = { id: 'bar', kind: 'chart', x: 3, y: 3, w: 6, h: 7 }
test('Legacy board positions and new pixel positions both round trip', () => {
  for (const width of [740, 835, 1064, 1253, 1456, 1637]) {
    const [box] = pixelLayout([item], width)
    assert.equal(box.y, 153)
    assert.equal(box.h, 341)
    for (const distance of [1, 3, 13, 29]) {
      const next = fitRect(box, width, {
        x: box.x + distance,
        y: box.y + distance,
        w: box.w - distance,
        h: box.h - distance,
      })
      const saved = saveRect(item, next, width)
      const [after] = pixelLayout([saved], width)
      assert.equal(after.x, box.x + distance)
      assert.equal(after.y, box.y + distance)
      assert.equal(after.w, box.w - distance)
      assert.equal(after.h, box.h - distance)
    }
  }
})
test('Keep cards on canvas and stack smaller screens in reading order', () => {
  const [box] = pixelLayout([item], 1100)
  const next = fitRect(box, 1100, { w: 920, x: 455, y: -12 })
  assert.equal(next.x + next.w, 1100)
  assert.equal(next.y, 0)
  const mobile = pixelLayout([item, { ...item, id: 'first', y: 0 }], 390, true)
  assert.equal(mobile[0].i, 'first')
  assert.equal(mobile[1].y, mobile[0].h + 16)
  assert.equal(mobile[1].w, 390)
  assert.equal(item.y, 3)
})
