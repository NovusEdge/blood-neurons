export class MapCanvas {
  constructor(canvas) { this.c = canvas; this.ctx = canvas.getContext('2d'); this.img = null }
  // Places the canvas over a slot rect in CSS pixels and returns the slot in device pixels.
  // The app picks the frame size, and CSS scales that frame to the slot.
  place(rect, dpr) {
    const [x, y, w, h] = rect
    Object.assign(this.c.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px`, display: w > 0 && h > 0 ? 'block' : 'none' })
    return [Math.round(w * dpr), Math.round(h * dpr)]
  }
  blit(rgba, w, h) {
    if (this.c.width !== w || this.c.height !== h) { this.c.width = w; this.c.height = h; this.img = null }
    this.img ??= new ImageData(w, h)
    this.img.data.set(rgba)
    this.ctx.putImageData(this.img, 0, 0)
  }
}
