import { app } from '../../../scripts/app.js';
import { api } from '../../../scripts/api.js';
import { installNameKeyedPersistence } from './e2go_persistence.js';
import { markSeparator, setWidgetVisible, widgetSecondaryTextColor, widgetFont, trackWidgetDraw, redrawNodeWidgets } from './e2go_hide_utils.js';

const MAGIC = 'Ideogram 4.6 Magic Prompt';

function enhancerNodeForExecution(root, id) {
    const parts = String(id ?? '').split(':');
    let graph = root;
    let node;
    for (let i = 0; i < parts.length; i++) {
        if (!parts[i]) return null;
        node = graph?.getNodeById?.(parts[i]);
        if (!node) return null;
        if (i < parts.length - 1) graph = node.subgraph;
    }
    return node;
}

app.registerExtension({
    name: 'e2go_nodes.PowderPromptEnhancer',
    beforeConfigureGraph(data) {
        const subgraphs = data.definitions?.subgraphs;
        if (!Array.isArray(subgraphs) || !subgraphs.some(g =>
            g.nodes?.some(n => n.type === 'PowderPromptEnhancer'))) return;
        // Native subgraph serialization can emit null for empty floatingLinks.
        // The frontend's reserved-link collector expects an array on reload.
        for (const graph of [data, ...subgraphs]) {
            if (graph.floatingLinks == null) graph.floatingLinks = [];
        }
    },
    nodeCreated(node) {
        if (node.comfyClass === 'PowderPromptVariant') {
            const variant = node.widgets?.find(w => w.name === 'variant');
            if (variant) {
                variant.options ||= {};
                variant.options.getOptionLabel = value => String(value).replace(
                    /^([123]) - /, (_, number) => ({
                        1: '1 · As in image — ',
                        2: '2 · Creative details — ',
                        3: '3 · Creative reinterpretation — ',
                    }[number]));
                variant.options.tooltip = '1: visible content only, no invented details. 2: preserve the scene and add interesting details. 3: a bolder creative variation preserving the main subject. Compact / Extended controls description length.';
            }
            return;
        }
        if (node.comfyClass !== 'PowderPromptEnhancer') return;
        let advanced = false;
        let refresh = () => {};
        const { findW } = installNameKeyedPersistence(node, {
            legacyAlign: (values, names) => Object.fromEntries(names.slice(0, values.length).map((n, i) => [n, values[i]])),
            afterRestore: () => refresh(),
        });
        const original = [...node.widgets];
        const section = (name) => {
            const w = node.addWidget('text', `_enhancer_${name}`, '', () => {});
            w.serialize = false;
            markSeparator(w, name, node, 320);
            return w;
        };
        const mode = section('Mode & context');
        const variation = section('Variation');
        const magic = section('Magic Prompt · Qwen3-VL 8B');
        const output = section('Output');
        const more = node.addWidget('button', 'Advanced ▸', null, () => { advanced = !advanced; refresh(); });
        more.serialize = false;
        const hint = node.addWidget('text', '_enhancer_hint', '', () => {});
        hint.serialize = false;
        hint.type = 'powder_enhancer_hint';
        hint.computeSize = () => [320, 52];
        hint.onPointerDown = () => true;
        hint.draw = function(ctx, n, width, y, height) {
            trackWidgetDraw(this, ctx, n, width, y, height);
            const method = findW('method')?.value;
            const lines = [
                method === MAGIC ? 'Magic: structured JSON; dedicated LoRA required.' : 'Auto / Text: compatible text backend, no Magic LoRA.',
                Number(findW('temperature')?.value) === 0 ? 'Temperature 0: seed does not change wording.' : 'Fixed seed: repeat. Randomize: new wording.',
                node._enhancerStatus || 'Encoder compatibility is checked when this node runs.',
            ];
            ctx.save(); ctx.font = widgetFont(11); ctx.textAlign = 'left';
            ctx.beginPath(); ctx.rect(8, y, width - 16, 52); ctx.clip();
            lines.forEach((text, i) => {
                ctx.fillStyle = i === 2 && node._enhancerError ? '#ef9a9a' : widgetSecondaryTextColor();
                ctx.fillText(text, 10, y + 13 + i * 16);
            });
            ctx.restore();
        };
        const take = (...names) => names.map(findW).filter(Boolean);
        const ordered = [mode, ...take('method', 'task'), variation,
            ...take('seed', 'control_after_generate', 'temperature'), output, ...take('max_length'),
            magic, ...take('magic_lora', 'magic_strength'), more, ...take('cache_mode'), hint];
        node.widgets = [...original.filter(w => !ordered.includes(w)), ...ordered];
        refresh = () => {
            const magicMode = findW('method')?.value === MAGIC;
            for (const w of [magic, ...take('magic_lora', 'magic_strength')]) setWidgetVisible(w, magicMode);
            for (const w of take('cache_mode')) setWidgetVisible(w, advanced);
            more.label = advanced ? 'Advanced ▾' : 'Advanced ▸';
            node.setSize([Math.max(360, node.size[0]), node.computeSize()[1]]);
            redrawNodeWidgets(node);
        };
        for (const w of original) {
            const previous = w.callback;
            w.callback = function(...args) {
                const result = previous?.apply(this, args);
                node._enhancerStatus = ''; node._enhancerError = false;
                refresh(); return result;
            };
        }
        const previousConnections = node.onConnectionsChange;
        node.onConnectionsChange = function(...args) {
            const result = previousConnections?.apply(this, args);
            node._enhancerStatus = ''; node._enhancerError = false;
            refresh(); return result;
        };
        node._enhancerRefresh = refresh;
        refresh();
    },
    setup() {
        api.addEventListener('powder.enhancer.status', ({ detail }) => {
            const node = enhancerNodeForExecution(app.rootGraph ?? app.graph?.rootGraph ?? app.graph, detail.node_id);
            if (node?.comfyClass !== 'PowderPromptEnhancer') return;
            node._enhancerStatus = detail.message;
            node._enhancerError = detail.error;
            const hint = node.widgets?.find(w => w.name === '_enhancer_hint');
            if (hint) hint.options = { ...hint.options, tooltip: detail.message };
            node._enhancerRefresh?.();
        });
    },
});
