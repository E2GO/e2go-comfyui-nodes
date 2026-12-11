"""Ideogram caption assembly; keep styles and LoRA triggers inside JSON."""
import json


def assemble46(text, trigger='', prefix='', suffix='', trigger_position='after', style_position='wrap'):
    """Preserve native 4.6 generation/edit captions and their instruction lists."""
    from .powder_conditioner import _assemble_prompt
    stripped = text.strip()
    if stripped.startswith('```'):
        stripped = stripped.split('\n', 1)[-1].rsplit('```', 1)[0].strip()
    if not stripped.startswith('{'):
        return _assemble_prompt(text, trigger, prefix, suffix, trigger_position, style_position)
    try:
        data = json.loads(stripped)
    except ValueError as exc:
        raise ValueError('Ideogram 4.6 caption is invalid JSON. Check the preview or select Original.') from exc
    owner = data.get('instruction_caption', data)
    key = 'high_level_instruction' if 'instruction_caption' in data else 'high_level_description'
    if not isinstance(owner, dict) or not isinstance(owner.get(key, ''), str):
        raise ValueError('Ideogram 4.6 caption must contain a text description or instruction.')
    owner[key] = _assemble_prompt(owner.get(key, ''), trigger, prefix, suffix, trigger_position, style_position)
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'))


def caption(text):
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[-1].rsplit('```', 1)[0].strip()
    if text.startswith('{'):
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise ValueError('Ideogram caption is invalid JSON. Check Enhanced Prompt Preview or select Original.') from exc
        if not isinstance(data.get('high_level_description', ''), str):
            raise ValueError('Ideogram high_level_description must be text.')
    else:
        data = {'high_level_description': text}
    style = data.get('style_description', {})
    if not isinstance(style, dict):
        raise ValueError('Ideogram style_description must be an object.')
    keys = ('aesthetics', 'lighting', 'medium', 'art_style') if 'art_style' in style else ('aesthetics', 'lighting', 'photo', 'medium')
    ordered = {key: style.get(key, '') for key in keys}
    if 'color_palette' in style:
        ordered['color_palette'] = style['color_palette']
    composition = data.get('compositional_deconstruction', {'background': '', 'elements': []})
    if not isinstance(composition, dict) or not isinstance(composition.get('elements', []), list):
        raise ValueError('Ideogram composition must contain an elements list.')
    return {'high_level_description': data.get('high_level_description', ''),
            'style_description': ordered, 'compositional_deconstruction': composition}


def assemble(text, trigger='', prefix='', suffix='', trigger_position='after', style_position='wrap'):
    data = caption(text)
    desc = data['high_level_description']
    data['high_level_description'] = ', '.join(x for x in (
        (trigger, desc) if trigger_position == 'before' else (desc, trigger)) if x and x.strip())
    aesthetics = data['style_description']['aesthetics']
    parts = (prefix, suffix, aesthetics) if style_position == 'before' else (
        (aesthetics, prefix, suffix) if style_position == 'after' else (prefix, aesthetics, suffix))
    data['style_description']['aesthetics'] = ', '.join(x for x in parts if x and x.strip())
    return json.dumps(data, ensure_ascii=False, indent=4)
