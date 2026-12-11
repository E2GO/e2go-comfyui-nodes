// Pre-queue context estimate only. Actual VAE-grid crop is shown after execution.
const cache = new WeakMap();
const value = (node, name) => node.widgets?.find(w => w.name === name)?.value;
const linked = (node, name) => node.inputs?.find(i => i.name === name)?.link != null;

export function contextRect(bounds, width, height, context = 0, grow = 0, aspect = null) {
    let [x0, y0, x1, y1] = bounds;
    x0 = Math.max(0, x0 - grow); y0 = Math.max(0, y0 - grow);
    x1 = Math.min(width, x1 + grow); y1 = Math.min(height, y1 + grow);
    const mx = (x1 - x0) * context / 100, my = (y1 - y0) * context / 100;
    x0 -= mx; x1 += mx; y0 -= my; y1 += my;
    if (aspect > 0) {
        if ((x1 - x0) / (y1 - y0) < aspect) {
            const extra = ((y1 - y0) * aspect - (x1 - x0)) / 2;
            x0 -= extra; x1 += extra;
            if (x0 < 0) { x1 -= x0; x0 = 0; }
            if (x1 > width) { x0 -= x1 - width; x1 = width; }
        } else {
            const extra = ((x1 - x0) / aspect - (y1 - y0)) / 2;
            y0 -= extra; y1 += extra;
            if (y0 < 0) { y1 -= y0; y0 = 0; }
            if (y1 > height) { y0 -= y1 - height; y1 = height; }
        }
    }
    x0 = Math.max(0, Math.trunc(x0)); y0 = Math.max(0, Math.trunc(y0));
    x1 = Math.min(width, Math.ceil(x1)); y1 = Math.min(height, Math.ceil(y1));
    return [x0, y0, x1 - x0, y1 - y0];
}

function bounds(state) {
    const previous = cache.get(state);
    if (previous?.mask === state.mask && previous.dirty === state.dirty) return previous.bounds;
    const w = state.width, h = state.height;
    const data = state.mask.getContext('2d').getImageData(0, 0, w, h).data;
    let x0 = w, y0 = h, x1 = 0, y1 = 0;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        if (data[(y * w + x) * 4 + 3] <= 255 * .05) continue;
        x0 = Math.min(x0, x); x1 = Math.max(x1, x + 1);
        y0 = Math.min(y0, y); y1 = Math.max(y1, y + 1);
    }
    const result = x1 > x0 && y1 > y0 ? [x0, y0, x1, y1] : null;
    cache.set(state, {mask: state.mask, dirty: state.dirty, bounds: result});
    return result;
}

export function cropPreview(canvas) {
    const state = canvas._e2goCanvasState, graph = canvas.graph;
    if (!graph || canvas.mode || linked(canvas, 'image') || !state?.mask || state.bgPending || !state.width || !state.height) return null;
    const source = (node, name, slot) => {
        const id = node.inputs?.find(i => i.name === name)?.link;
        const edge = graph.links?.get?.(id) ?? graph.links?.[id];
        return edge?.origin_id === canvas.id && edge.origin_slot === slot;
    };
    // Do not invent one region for ambiguous branches or runtime mask processors.
    const targets = (graph._nodes || []).filter(n => !n.mode && (n.comfyClass || n.type) === 'PowderImageConditioning'
        && source(n, 'pixels', 0));
    if (targets.length !== 1) return null;
    const n = targets[0];
    if (!source(n, 'mask', 1) || ['mode','ignore_mask','context_percent','mask_grow','crop_to_mask','crop_width','crop_height']
        .some(key => linked(n, key))) return null;
    const mode = value(n, 'mode');
    if (mode === 'Generate' || value(n, 'ignore_mask')) return null;
    let sizing = value(n, 'crop_to_mask');
    if (mode === 'Repair' && sizing === 'off') sizing = 'auto';
    if (!sizing || sizing === 'off') return null;
    const bbox = bounds(state);
    if (!bbox) return null;
    const rect = contextRect(bbox, state.width, state.height, Number(value(n,'context_percent')) || 0,
        Number(value(n,'mask_grow')) || 0, sizing === 'fixed' ? value(n,'crop_width') / value(n,'crop_height') : null);
    const coverage = rect[2] * rect[3] / (state.width * state.height);
    return {rect, coverage, label: coverage >= .85 ? 'Context preview: nearly full image — consider Repaint' : 'Crop context preview — grid aligned on Queue'};
}
