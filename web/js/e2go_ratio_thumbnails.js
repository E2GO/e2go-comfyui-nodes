// Display-only aspect ratio swatches. Never change combo values or labels.
import { app } from "../../../scripts/app.js";
const owners = new Set();
let observer, frame = 0, legacyOwner = null;
let legacyMenus = [];

export function ratioSize(label, edge = 16) {
    const match = /^(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)(?:\s|$)/.exec(String(label));
    if (!match) return null;
    const x = Number(match[1]), y = Number(match[2]);
    if (!(x > 0 && y > 0)) return null;
    return [edge * x / Math.max(x, y), edge * y / Math.max(x, y)];
}

function decorate(element, value) {
    const size = ratioSize(value);
    if (!size) return;
    element.classList.add('powder-ratio-swatch');
    element.style.setProperty('--powder-ratio-width', `${size[0]}px`);
    element.style.setProperty('--powder-ratio-height', `${size[1]}px`);
}

function refresh() {
    frame = 0;
    for (const node of owners) {
        if (node.graph !== app.graph) continue;
        const widget = node.widgets?.find(w => w.name === 'aspect_ratio');
        if (!widget) continue;
        const values = new Set(widget.options?.values || []);
        for (const field of document.querySelectorAll('[data-widget-name="aspect_ratio"] [node-id]')) {
            if (String(node.id) !== field.getAttribute('node-id')) continue;
            const trigger = field.querySelector('[role="combobox"]');
            const selected = trigger?.querySelector('[data-part="widget-value"]');
            if (selected) decorate(selected, widget.value);
            const menu = document.getElementById(trigger?.getAttribute('aria-controls'));
            if (!menu) continue;
            for (const option of menu.querySelectorAll('[role="option"]')) {
                const value = option.getAttribute('aria-label') || option.textContent.trim();
                if (values.has(value)) decorate(option, value);
            }
        }
    }
    if (legacyOwner && owners.has(legacyOwner)) {
        const values = new Set(legacyOwner.widgets?.find(w => w.name === 'aspect_ratio')?.options?.values || []);
        for (const menu of legacyMenus.filter(menu => menu.isConnected)) {
            for (const option of menu.querySelectorAll('.litemenu-entry')) {
                const value = option.textContent.trim();
                if (values.has(value)) decorate(option, value);
            }
        }
    }
}

function schedule() {
    if (!frame) frame = requestAnimationFrame(refresh);
}

export function installRatioThumbnails(node) {
    owners.add(node);
    if (!document.getElementById('powder-ratio-swatch-style')) {
        const style = document.createElement('style');
        style.id = 'powder-ratio-swatch-style';
        style.textContent = `
            .powder-ratio-swatch::before {
                content: ""; display: inline-block; box-sizing: border-box;
                width: var(--powder-ratio-width); height: var(--powder-ratio-height);
                flex: 0 0 var(--powder-ratio-width); vertical-align: middle;
                margin-right: 7px; border-radius: 2px;
                background: currentColor; opacity: .65; pointer-events: none;
            }
            [role="option"].powder-ratio-swatch { column-gap: 0; }
        `;
        document.head.appendChild(style);
    }
    if (!observer) {
        observer = new MutationObserver(schedule);
        observer.observe(document.body, {subtree: true, childList: true, characterData: true,
            attributes: true, attributeFilter: ['aria-expanded', 'aria-controls', 'aria-label', 'textvalue']});
    }
    const widget = node.widgets?.find(w => w.name === 'aspect_ratio');
    if (widget?.onClick) {
        const onClick = widget.onClick;
        widget.onClick = function (...args) {
            legacyOwner = node;
            const previous = new Set(document.querySelectorAll('.litecontextmenu'));
            const result = onClick.apply(this, args);
            legacyMenus = [...document.querySelectorAll('.litecontextmenu')].filter(menu => !previous.has(menu));
            schedule();
            return result;
        };
    }
    const removed = node.onRemoved;
    node.onRemoved = function (...args) {
        owners.delete(node);
        if (legacyOwner === node) { legacyOwner = null; legacyMenus = []; }
        if (!owners.size) {
            observer?.disconnect(); observer = null;
            if (frame) cancelAnimationFrame(frame);
            frame = 0;
        }
        return removed?.apply(this, args);
    };
    schedule();
}
