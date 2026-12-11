"""Native Ideogram 4.6 Magic Prompt with the shared, unmodified CLIP loader."""
import json
from .powder_references import unpack_references

_FAITHFUL = ('Preserve explicit user facts and the requested framing. The editable instructions below define '
    'the permitted amount of subject detail. At MINIMAL, every JSON field stays literal; element descriptions '
    'must not add attributes absent from the user request. At detailed levels, develop the subject only to '
    'the extent authorized by those instructions. Do not add locations, furniture, floors or standalone props '
    'unless the user requested them. This applies inside the headline and every element description, even '
    'when the background field is empty. Keep unspecified surroundings unmentioned. Editorial rules '
    'are not image content. Editing preserves all requested invariants.\n')
_CAPTION_FORMAT = ('OUTPUT CONTRACT: Return one bare JSON object with high_level_description and '
    'compositional_deconstruction containing background and elements. Each element has type obj or text and desc; '
    'text elements have exact user-requested text. No bbox, aspect_ratio or style_description. All descriptions in '
    'English. Never quote these editorial instructions. For MINIMAL preserve the original meaning and length; '
    'empty background and a short subject element are valid.')
_EDIT_FORMAT = ('OUTPUT CONTRACT: Return one bare JSON object with instruction_caption containing '
    'high_level_instruction and the lists content_change_instructions, content_that_stay_the_same, '
    'style_change_instructions, style_that_stay_the_same. List entries contain type and desc. '
    'Describe only the requested edits. No bounding boxes or coordinates. Keep reference identifiers and exact lettering. '
    'Do not replace the edit with a description of a newly invented scene.')


class PowderIdeogram46MagicPrompt:
    DEPRECATED = True
    @classmethod
    def INPUT_TYPES(cls):
        import folder_paths
        return {'required': {
            'clip': ('CLIP',),
            'prompt': ('STRING', {'multiline': True, 'forceInput': True}),
            'lora_name': (folder_paths.get_filename_list('loras'),),
            'seed': ('INT', {'default': 0, 'min': 0, 'max': 0xffffffffffffffff, 'control_after_generate': True}),
            'max_length': ('INT', {'default': 2048, 'min': 1, 'max': 32768}),
            'temperature': ('FLOAT', {'default': .2, 'min': 0., 'max': 2., 'step': .01}),
        }, 'optional': {
            'system_prompt': ('STRING', {'forceInput': True, 'tooltip': 'Additional user instructions. Native trained system prompts are preserved.'}),
            'image': ('IMAGE',),
            'references': ('POWDER_REFS', {'lazy': True}),
            'width': ('INT', {'forceInput': True}),
            'height': ('INT', {'forceInput': True}),
            'lora_strength': ('FLOAT', {'default': .05, 'min': 0., 'max': 1., 'step': .05,
                'tooltip': '0.05 is the conservative default for detail control. Higher strengths can override instructions and invent a scene.'}),
        }, 'hidden': {'graph': 'PROMPT', 'unique_id': 'UNIQUE_ID'}}

    RETURN_TYPES = ('STRING',)
    RETURN_NAMES = ('enhanced_prompt',)
    FUNCTION = 'enhance'
    CATEGORY = 'e2go'
    DESCRIPTION = ('Native Ideogram 4.6 Magic Prompt. Applies the Magic Prompt LoRA to a clone of the shared '
                   'Qwen3-VL encoder; use the original encoder for conditioning. Source image enables Edit. '
                   'Uses a single caption pass with the editable master in the system prompt; skips native scene expansion. '
                   'Seed controls rewriting; use randomize for a new variation. Requires ComfyUI with Ideogram 4.6.')

    def check_lazy_status(self, image=None, references=None, graph=None, unique_id=None, **kwargs):
        connected = 'references' in ((graph or {}).get(str(unique_id), {}).get('inputs') or {})
        return ['references'] if connected and image is not None and references is None else []

    def enhance(self, clip, prompt, lora_name, seed, max_length=2048, temperature=.2,
                system_prompt='', image=None, references=None, width=None, height=None, lora_strength=.05, **kwargs):
        from nodes import LoraLoader
        from comfy_extras.nodes_ideogram4 import (MAGIC_PROMPT_T2I_CAPTION, MAGIC_PROMPT_EDIT,
            magic_prompt_reference, magic_prompt_aspect_ratio, INSTRUCTION_KEYS, ELEMENT_KEYS)
        from utils.json_util import extract_first_json_object
        if not hasattr(self, '_loader'):
            self._loader = LoraLoader()
        patched = self._loader.load_lora(None, clip, lora_name, 0.0, lora_strength)[1]
        images = []
        if image is not None:
            images = [frame[i:i+1] for frame in [image, *unpack_references(references)] for i in range(frame.shape[0])]
        editing = bool(images)
        system = (MAGIC_PROMPT_EDIT if editing else MAGIC_PROMPT_T2I_CAPTION) + '\n\n' + _FAITHFUL
        system += system_prompt.strip() + '\n\n' + (_EDIT_FORMAT if editing else _CAPTION_FORMAT)
        if editing:
            ratios = '\n'.join(f'image {i}: {magic_prompt_aspect_ratio(im.shape[2], im.shape[1])}' for i, im in enumerate(images, 1))
            prompt = f'REFERENCE IMAGE ASPECT RATIOS:\n{ratios}\n\nUSER PROMPT:\n{prompt}'
        elif width is not None and height is not None:
            prompt = f'Aspect ratio: {magic_prompt_aspect_ratio(width, height)}\nUSER PROMPT:\n{prompt}'
        tokens = patched.tokenize(prompt, images=[magic_prompt_reference(im) for im in images],
                                  system_prompt=system, thinking=False, min_length=1)
        raw = patched.decode(patched.generate(tokens, do_sample=temperature > 0, max_length=max_length,
            temperature=temperature, top_k=20, top_p=.8, min_p=0., repetition_penalty=1.,
            presence_penalty=0., seed=seed, mtp=False)).strip()
        data = extract_first_json_object(raw)
        if not isinstance(data, dict):
            raise ValueError('Magic Prompt returned no JSON caption. Increase max_length or try another seed.')
        if editing:
            instruction = data.get('instruction_caption')
            if not isinstance(instruction, dict) or not isinstance(instruction.get('high_level_instruction'), str):
                raise ValueError('Magic Prompt returned no edit instruction caption. Check the master prompt.')
            data = {'instruction_caption': {k: instruction[k] for k in INSTRUCTION_KEYS if k in instruction}}
        else:
            composition = data.get('compositional_deconstruction')
            if not isinstance(data.get('high_level_description'), str) or not isinstance(composition, dict) or not isinstance(composition.get('elements'), list):
                raise ValueError('Magic Prompt returned an incomplete generation caption. Increase max_length or check the master prompt.')
            composition = dict(composition)
            composition['elements'] = [{k: e[k] for k in ELEMENT_KEYS if k in e} for e in composition['elements'] if isinstance(e, dict)]
            data = {'high_level_description': data['high_level_description'], 'compositional_deconstruction': composition}
        return (json.dumps(data, ensure_ascii=False, separators=(',', ':')),)


NODE_CLASS_MAPPINGS = {'PowderIdeogram46MagicPrompt': PowderIdeogram46MagicPrompt}
NODE_DISPLAY_NAME_MAPPINGS = {'PowderIdeogram46MagicPrompt': 'Powder Ideogram 4.6 Magic Prompt'}
